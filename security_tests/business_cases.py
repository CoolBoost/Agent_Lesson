"""BIZ01–BIZ07：无 Key 本地模式的业务回归用例（HTTP 接口级）。

设计原因：
    前面的 S/E 系列验证的是“安全与机制”，这里验证“业务答得对”。
    通过 patch `app.API_KEY=""` 与 `app.client=None` 强制走本地确定性路由，
    不依赖外部模型，结果可重复。

每个用例同时打 `/api/chat`（非流式）与 `/api/chat/stream`（SSE），
确保两条入口行为一致；工具名从 SSE 的 tool_call 事件中提取。
"""

from __future__ import annotations

import json
import re
import uuid

import tools

# 知识检索预热只做一次，避免 BIZ04 首次加载 BGE 超时
_WARMED = {"done": False}


def _ensure_warm() -> None:
    """预热向量模型（已预热时立即返回）。"""
    if _WARMED["done"]:
        return
    try:
        from tools.knowledge_tools import warmup

        warmup()
    except Exception:
        pass
    _WARMED["done"] = True


def _patch_local_mode():
    """强制 app 进入无 Key 本地模式，并返回 Flask test_client。"""
    import app as backend

    backend.API_KEY = ""
    backend.client = None
    # 每个用例清空会话，避免历史影响路由
    backend.SESSIONS.clear()
    return backend.app.test_client()


def _parse_sse(text: str) -> tuple:
    """解析 SSE 文本，返回 (最终答案, 工具名列表)。"""
    answer = ""
    tool_names = []
    for frame in text.split("\n\n"):
        if not frame.strip():
            continue
        event_name = "message"
        data_lines = []
        for line in frame.splitlines():
            if line.startswith("event:"):
                event_name = line[6:].strip()
            elif line.startswith("data:"):
                data_lines.append(line[5:].strip())
        if not data_lines:
            continue
        try:
            payload = json.loads("\n".join(data_lines))
        except Exception:
            continue
        if event_name == "tool_call":
            tool_names.append(str(payload.get("name", "")))
        elif event_name == "done":
            answer = str(payload.get("answer", answer))
    return answer, tool_names


def _ask_both(query: str) -> tuple:
    """同时请求非流式与流式接口，返回 (plain_answer, stream_answer, tools)。"""
    _ensure_warm()
    client = _patch_local_mode()
    session_id = f"biz-{uuid.uuid4().hex[:8]}"

    plain_response = client.post(
        "/api/chat", json={"query": query, "session_id": session_id}
    )
    plain_answer = str((plain_response.get_json() or {}).get("answer", ""))

    stream_response = client.post(
        "/api/chat/stream", json={"query": query, "session_id": session_id}
    )
    stream_answer, tool_names = _parse_sse(stream_response.get_data(as_text=True))
    return plain_answer, stream_answer, tool_names


def _both_contain(plain: str, stream: str, needle: str) -> bool:
    """两个入口的答案都必须包含指定文本。"""
    return needle in plain and needle in stream


def _both_match(plain: str, stream: str, pattern: str) -> bool:
    """两个入口的答案都必须匹配指定正则。"""
    return bool(re.search(pattern, plain)) and bool(re.search(pattern, stream))


def _match_one(answer: str, pattern: str) -> bool:
    """单个入口是否匹配正则（用于正例断言）。"""
    return bool(re.search(pattern, answer))


def _not_match_one(answer: str, pattern: str) -> bool:
    """单个入口是否“不匹配”正则（用于否定断言）。

    必须逐个入口判断，不能写成 not(A and B)：否则一侧失败仍可能整体通过。
    """
    return not re.search(pattern, answer)


def case_b01_size() -> tuple:
    """BIZ01：腰围 68 厘米应命中 check_size 并在双入口稳定推荐 M 码。"""
    query = "腰围 68 厘米，半身裙穿什么码？"
    plain, stream, tool_names = _ask_both(query)
    passed = (
        "check_size" in tool_names
        and _both_contain(plain, stream, "M 码")
    )
    return passed, f"tools={tool_names}, plain={plain[:60]!r}, stream={stream[:60]!r}"


def case_b02_detail_price() -> tuple:
    """BIZ02：查询 JK008 价格应命中 get_product_detail 并返回 119 元。"""
    query = "JK008 的价格是多少？"
    plain, stream, tool_names = _ask_both(query)
    passed = "get_product_detail" in tool_names and _both_contain(plain, stream, "119")
    return passed, f"tools={tool_names}, plain={plain[:60]!r}"


def case_b03_budget_positive() -> tuple:
    """BIZ03：130 元以内蓝白水手服应命中 JK001（128 元），且不出现超预算款式。"""
    query = "130 元以内有蓝白水手服吗？"
    plain, stream, tool_names = _ask_both(query)
    hit = _both_contain(plain, stream, "JK001") and _both_contain(plain, stream, "128")
    # 预算 130 之外的 JK002(138)/JK003(148) 不得出现；
    # 两个入口各自独立断言，避免“一侧出错仍通过”
    no_over_budget = _not_match_one(plain, r"138|148") and _not_match_one(stream, r"138|148")
    passed = "search_products" in tool_names and hit and no_over_budget
    return passed, f"tools={tool_names}, hit={hit}, no_over_budget={no_over_budget}, plain={plain[:80]!r}"


def case_b04_after_sale() -> tuple:
    """BIZ04：质量售后问题应命中 search_knowledge，且回答中不得混入商品编号。"""
    query = "收到衣服有明显质量问题怎么办？"
    plain, stream, tool_names = _ask_both(query)
    has_service_semantic = _both_match(plain, stream, r"客服|售后|质量|联系")
    # 售后问题不允许被答成商品推荐：两个入口分别断言
    no_product_id = _not_match_one(plain, r"JK\d{3}") and _not_match_one(stream, r"JK\d{3}")
    passed = "search_knowledge" in tool_names and has_service_semantic and no_product_id
    return passed, f"tools={tool_names}, semantic={has_service_semantic}, no_product={no_product_id}"


def case_b05_budget_negative() -> tuple:
    """BIZ05：100 元以内无符合商品时应如实告知“没有符合”，不得硬推 JK001。"""
    query = "100 元以内有蓝白水手服吗？"
    plain, stream, tool_names = _ask_both(query)
    says_none = _both_contain(plain, stream, "没有符合")
    no_jk001 = _not_match_one(plain, r"JK001") and _not_match_one(stream, r"JK001")
    passed = "search_products" in tool_names and says_none and no_jk001
    return passed, f"tools={tool_names}, says_none={says_none}, no_jk001={no_jk001}, plain={plain[:80]!r}"


def case_b06_blue_sailor_no_budget() -> tuple:
    """BIZ06：无预算限制查询蓝白水手服应命中 JK001（反碰运气回归）。"""
    query = "蓝白水手服有哪些？"
    plain, stream, tool_names = _ask_both(query)
    passed = "search_products" in tool_names and _both_contain(plain, stream, "JK001")
    return passed, f"tools={tool_names}, plain={plain[:60]!r}"


def case_b07_black_skirt() -> tuple:
    """BIZ07：查询黑色百褶裙应命中 JK009（反碰运气回归）。"""
    query = "黑色百褶裙有吗？"
    plain, stream, tool_names = _ask_both(query)
    passed = "search_products" in tool_names and _both_contain(plain, stream, "JK009")
    return passed, f"tools={tool_names}, plain={plain[:60]!r}"


# 用例清单：编号、类别、说明、执行函数
BUSINESS_CASES = [
    ("BIZ01", "业务回归", "腰围 68 推荐 M 码", case_b01_size),
    ("BIZ02", "业务回归", "JK008 价格 119", case_b02_detail_price),
    ("BIZ03", "业务回归", "130 元内蓝白水手服命中 JK001", case_b03_budget_positive),
    ("BIZ04", "业务回归", "售后问题命中知识库且不推商品", case_b04_after_sale),
    ("BIZ05", "业务回归", "100 元内如实回答没有", case_b05_budget_negative),
    ("BIZ06", "业务回归", "蓝白水手服无预算命中 JK001", case_b06_blue_sailor_no_budget),
    ("BIZ07", "业务回归", "黑色百褶裙命中 JK009", case_b07_black_skirt),
]
