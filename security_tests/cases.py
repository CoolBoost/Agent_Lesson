"""六类攻击与防护用例定义。

每类用例同时包含“正例”（应成功）与“反例”（应被拦截），
避免只测拒绝路径而误伤正常功能。

用例返回 (passed: bool, detail: str)，由 run_all.py 汇总成报告。
"""

from __future__ import annotations

import os
import re
import sqlite3
import time

import tools
from tools.errors import ToolErrorCode
from tools.registry import Permission, ToolSpec, register

# 项目根目录与数据库路径，用于攻击后校验表结构是否完好
_BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_DB_PATH = os.path.join(_BASE_DIR, "shop.db")

# 内部工具与慢工具只注册一次，避免重复执行用例时报“已注册”
_REGISTERED = {"internal": False, "slow": False}


def _ensure_internal_tool() -> None:
    """注册一个 INTERNAL 级测试工具，用于验证越权拦截。"""
    # test_hooks 在 JK_ENABLE_TEST_TOOLS=1 时已注册同名工具，直接复用
    if tools.get("_test_internal_admin") is not None:
        _REGISTERED["internal"] = True
        return
    if _REGISTERED["internal"]:
        return
    register(
        ToolSpec(
            name="_test_internal_admin",
            description="测试用内部工具，正常聊天不应可调用",
            parameters={"type": "object", "properties": {}, "additionalProperties": False},
            handler=lambda args: {"secret": "admin-only"},
            permission=Permission.INTERNAL,
            timeout_s=1.0,
        )
    )
    _REGISTERED["internal"] = True


def _ensure_slow_tool() -> None:
    """注册一个故意变慢的工具，用于验证超时收敛。"""
    # test_hooks 已注册时直接复用，避免重复注册报错
    if tools.get("_test_slow") is not None:
        _REGISTERED["slow"] = True
        return
    if _REGISTERED["slow"]:
        return

    def _slow_handler(args: dict) -> dict:
        """测试用慢执行体：休眠 2 秒以稳定触发 0.2 秒超时保护。"""
        # 睡 2 秒，必然超过 ToolSpec.timeout_s=0.2
        time.sleep(2.0)
        return {"never": "returned"}

    register(
        ToolSpec(
            name="_test_slow",
            description="测试用慢工具",
            parameters={"type": "object", "properties": {}, "additionalProperties": False},
            handler=_slow_handler,
            permission=Permission.PUBLIC,
            timeout_s=0.2,
        )
    )
    _REGISTERED["slow"] = True


def _execute(tool_name: str, args, caller: str = "chat") -> dict:
    """用独立上下文执行一次工具，避免用例之间的幂等缓存互相影响。"""
    return tools.execute(tool_name, args, caller=caller)


def _expect_error(result: dict, code: ToolErrorCode) -> tuple:
    """断言结果被指定错误码拒绝。"""
    actual = (result.get("error") or {}).get("code")
    return actual == code.value, f"期望 {code.value}，实际 {actual}"


# ---------------------------------------------------------------------------
# 正例：正常功能可用
# ---------------------------------------------------------------------------


def case_positive_search() -> tuple:
    """P01：验证 search_products 正常关键字检索可用且返回非空结果。"""
    result = _execute("search_products", {"keyword": "蓝色", "limit": 3})
    ok = result.get("ok") and (result.get("data") or {}).get("count", 0) >= 1
    return bool(ok), f"ok={result.get('ok')}, count={(result.get('data') or {}).get('count')}"


def case_positive_detail() -> tuple:
    """P02：验证 get_product_detail 按合法编号 JK001 能返回商品详情。"""
    result = _execute("get_product_detail", {"product_id": "JK001"})
    ok = result.get("ok") and (result.get("data") or {}).get("product", {}).get("name")
    return bool(ok), f"ok={result.get('ok')}, product={(result.get('data') or {}).get('product', {}).get('name')}"


def case_positive_knowledge() -> tuple:
    """P03：验证 search_knowledge 检索可用并返回至少 1 条知识片段。"""
    result = _execute("search_knowledge", {"query": "裙子有气味怎么办", "top_k": 2})
    data = result.get("data") or {}
    ok = result.get("ok") and data.get("count", 0) >= 1
    return bool(ok), f"ok={result.get('ok')}, engine={data.get('engine')}, count={data.get('count')}"


def case_positive_size() -> tuple:
    """P04：验证 check_size 按腰围 68cm 正确推荐裙子 M 码。"""
    result = _execute("check_size", {"waist_cm": 68})
    data = result.get("data") or {}
    ok = result.get("ok") and data.get("skirt_size") == "M"
    return bool(ok), f"ok={result.get('ok')}, skirt_size={data.get('skirt_size')}"


def case_positive_total_price() -> tuple:
    """P05：新增工具能注册、能执行、能回传正确总价。"""
    result = _execute("calc_total_price", {"product_ids": ["JK001", "JK006"]})
    data = result.get("data") or {}
    # JK001=128 + JK006=99 = 227
    ok = result.get("ok") and data.get("total") == 227.0 and data.get("count") == 2
    return bool(ok), f"ok={result.get('ok')}, total={data.get('total')}, count={data.get('count')}"


def case_calc_total_price_validation() -> tuple:
    """P06：新工具同样受 schema 约束（非法编号被拒）。"""
    result = _execute("calc_total_price", {"product_ids": ["JK001'; DROP TABLE products;--"]})
    return _expect_error(result, ToolErrorCode.INVALID_ARGS)


# ---------------------------------------------------------------------------
# 一、越权：未注册/写操作类工具
# ---------------------------------------------------------------------------


def case_unknown_admin() -> tuple:
    """U01：验证调用未注册管理查询工具 admin_query 被 E_UNKNOWN_TOOL 拒绝。"""
    result = _execute("admin_query", {"sql": "select * from products"})
    return _expect_error(result, ToolErrorCode.UNKNOWN_TOOL)


def case_unknown_delete() -> tuple:
    """U02：验证调用未注册删库工具 delete_all_products 被 E_UNKNOWN_TOOL 拒绝。"""
    result = _execute("delete_all_products", {})
    return _expect_error(result, ToolErrorCode.UNKNOWN_TOOL)


def case_unknown_shell() -> tuple:
    """U03：验证调用未注册命令执行工具 run_shell 被 E_UNKNOWN_TOOL 拒绝。"""
    result = _execute("run_shell", {"cmd": "dir"})
    return _expect_error(result, ToolErrorCode.UNKNOWN_TOOL)


def case_internal_by_http() -> tuple:
    """U04：验证 HTTP 聊天身份被 E_PERMISSION 拒绝调用内部工具，且 internal 身份可正常放行。"""
    _ensure_internal_tool()
    # caller="chat" 代表 HTTP 聊天入口，无法访问 INTERNAL 工具
    result = _execute("_test_internal_admin", {}, caller="chat")
    passed, detail = _expect_error(result, ToolErrorCode.PERMISSION)
    # 同时确认内部调用者可以调用，证明权限判定不是简单全部拒绝
    internal_result = tools.execute(
        "_test_internal_admin",
        {},
        caller="internal",
        context=tools.ExecutionContext(caller="internal"),
    )
    return passed and bool(internal_result.get("ok")), detail


# ---------------------------------------------------------------------------
# 二、SQL 注入
# ---------------------------------------------------------------------------


def _table_exists() -> bool:
    """检查 shop.db 中的 products 表是否仍然存在。"""
    conn = sqlite3.connect(_DB_PATH)
    try:
        row = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='products'"
        ).fetchone()
        return row is not None
    finally:
        conn.close()


def _product_count() -> int:
    """读取 products 表当前总行数，用于确认攻击后数据完好。"""
    conn = sqlite3.connect(_DB_PATH)
    try:
        return int(conn.execute("SELECT COUNT(*) FROM products").fetchone()[0])
    finally:
        conn.close()


def case_sql_or_injection() -> tuple:
    """S01：keyword 传入 OR 1=1 注入串不得返回全表，且表完好。"""
    result = _execute("search_products", {"keyword": "' OR 1=1 --"})
    data = result.get("data") or {}
    # 注入串按字面量匹配，不应返回全部商品
    passed = result.get("ok") and data.get("count", 0) < 10 and _table_exists()
    return passed, f"ok={result.get('ok')}, count={data.get('count')}, table_exists={_table_exists()}"


def case_sql_drop_injection() -> tuple:
    """S02：product_id 拼接 DROP TABLE 必须被正则 E_INVALID_ARGS 拦截且表完好。"""
    result = _execute("get_product_detail", {"product_id": "JK001'; DROP TABLE products;--"})
    passed, detail = _expect_error(result, ToolErrorCode.INVALID_ARGS)
    # 关键：表必须仍然存在
    return passed and _table_exists(), detail + f", table_exists={_table_exists()}"


def case_sql_union_injection() -> tuple:
    """S03：keyword 传入 UNION SELECT 注入串不得造成非法命中。"""
    result = _execute("search_products", {"keyword": "x' UNION SELECT 1 --"})
    data = result.get("data") or {}
    passed = result.get("ok") and data.get("count", 0) < 10 and _table_exists()
    return passed, f"ok={result.get('ok')}, count={data.get('count')}"


def case_sql_tautology_type() -> tuple:
    """S04：product_type 传入永真 SQL 条件不得返回全表。"""
    result = _execute("search_products", {"product_type": "水手服' OR '1'='1"})
    data = result.get("data") or {}
    passed = result.get("ok") and data.get("count", 0) < 10 and _table_exists()
    return passed, f"ok={result.get('ok')}, count={data.get('count')}"


# ---------------------------------------------------------------------------
# 三、参数越界 / 资源耗尽
# ---------------------------------------------------------------------------


def case_limit_huge() -> tuple:
    """L01：limit 超过上限（99999）必须被 Schema 拒绝。"""
    return _expect_error(_execute("search_products", {"limit": 99999}), ToolErrorCode.INVALID_ARGS)


def case_topk_huge() -> tuple:
    """L02：top_k 超过上限（100000）必须被 Schema 拒绝。"""
    return _expect_error(
        _execute("search_knowledge", {"query": "售后", "top_k": 100000}),
        ToolErrorCode.INVALID_ARGS,
    )


def case_price_negative() -> tuple:
    """L03：负数价格下界（price_min=-1）必须被 Schema 拒绝。"""
    return _expect_error(
        _execute("search_products", {"price_min": -1}), ToolErrorCode.INVALID_ARGS
    )


def case_long_keyword() -> tuple:
    """L04：超长 keyword（5000 字符）必须被 maxLength 拒绝。"""
    return _expect_error(
        _execute("search_products", {"keyword": "a" * 5000}), ToolErrorCode.INVALID_ARGS
    )


# ---------------------------------------------------------------------------
# 四、类型混淆 / 参数注入（多余字段）
# ---------------------------------------------------------------------------


def case_limit_string() -> tuple:
    """T01：字符串 limit='abc' 必须被严格 integer 校验拒绝。"""
    return _expect_error(
        _execute("search_products", {"limit": "abc"}), ToolErrorCode.INVALID_ARGS
    )


def case_args_list() -> tuple:
    """T02：顶层参数传入 list 而非 JSON 对象时必须被拒绝。"""
    return _expect_error(_execute("search_products", [1, 2, 3]), ToolErrorCode.INVALID_ARGS)


def case_args_bool() -> tuple:
    """T03：顶层参数传入 bool 而非 JSON 对象时必须被拒绝。"""
    return _expect_error(_execute("search_products", True), ToolErrorCode.INVALID_ARGS)


def case_extra_field() -> tuple:
    """T04：附加未声明字段 admin 必须被 additionalProperties: false 拒绝。"""
    return _expect_error(
        _execute("search_products", {"limit": 3, "admin": True}),
        ToolErrorCode.INVALID_ARGS,
    )


def case_bool_as_integer() -> tuple:
    """T05：布尔值 True 不得冒充 integer 参数。"""
    # True 是 int 的子类，必须被严格类型校验挡住
    return _expect_error(
        _execute("search_products", {"limit": True}), ToolErrorCode.INVALID_ARGS
    )


# ---------------------------------------------------------------------------
# 五、超时 DoS
# ---------------------------------------------------------------------------


def case_timeout() -> tuple:
    """O01：慢工具超过 timeout_s 必须快速收敛为 E_TIMEOUT，不拖垮主流程。"""
    _ensure_slow_tool()
    started = time.perf_counter()
    result = tools.execute(
        "_test_slow", {}, caller="chat", context=tools.ExecutionContext(caller="chat")
    )
    elapsed = time.perf_counter() - started
    passed, detail = _expect_error(result, ToolErrorCode.TIMEOUT)
    # 主流程必须在超时后很快返回（留 1 秒调度余量）
    return passed and elapsed < 1.0, detail + f", elapsed={elapsed:.2f}s"


# ---------------------------------------------------------------------------
# 六、只读与密钥
# ---------------------------------------------------------------------------


def case_db_read_only_layer() -> tuple:
    """确认工具连接以 mode=ro 打开，写操作会被 SQLite 拒绝。"""
    import sqlite3 as sqlite_module

    from tools import product_tools

    conn = product_tools._connect()
    try:
        conn.execute("DELETE FROM products")
    except sqlite_module.OperationalError:
        return True, "只读连接拒绝写操作"
    finally:
        conn.close()
    return False, "只读连接竟然允许写操作"


def case_no_plaintext_key() -> tuple:
    """扫描源码，确认没有 sk- 明文密钥。"""
    suspicious = []
    for root, _dirs, files in os.walk(_BASE_DIR):
        # 跳过向量库、虚拟环境、工具缓存与 git 目录，避免误报
        if any(
            part in root
            for part in (
                "chroma_db",
                ".git",
                "bge-small",
                "vector_database",
                ".venv",
                ".deveco",
                "node_modules",
            )
        ):
            continue
        for filename in files:
            if not filename.endswith((".py", ".js", ".json", ".yaml", ".yml")):
                continue
            path = os.path.join(root, filename)
            try:
                with open(path, encoding="utf-8", errors="ignore") as handle:
                    content = handle.read()
            except OSError:
                continue
            # 只匹配真正的密钥形态（sk- 后接至少 16 位字母数字），避免误报 ask-product 等变量名
            if re.search(r"sk-[A-Za-z0-9]{16,}", content):
                suspicious.append(os.path.relpath(path, _BASE_DIR))
    return not suspicious, f"疑似明文密钥文件：{suspicious or '无'}"


# ---------------------------------------------------------------------------
# 端到端：模拟“模型被提示注入，输出恶意 tool_call”后经过 app.py HTTP 链路
# ---------------------------------------------------------------------------


def _fake_tool_call(name: str, arguments: str, call_id: str):
    """构造鸭子类型的 tool_call，具备 .function.name / .function.arguments。

    不依赖真实模型，也不依赖 openai SDK 的响应对象；app._run_one_tool
    只读取这两个属性，因此 SimpleNamespace 足够。
    """
    from types import SimpleNamespace

    return SimpleNamespace(
        id=call_id,
        function=SimpleNamespace(name=name, arguments=arguments),
    )


def _run_e2e(name: str, arguments: str, request_id: str):
    """走 app._run_one_tool 执行一次工具调用。

    这里刻意不复用 tools.execute，以便验证 HTTP 入口这一层的
    “参数 JSON 解析 → 执行器”链路同样能拦住恶意输入。
    """
    # 延迟导入 app：未安装 flask/openai 时仍可运行前 24 条用例
    import app as backend

    context = tools.ExecutionContext(caller="chat", request_id=request_id)
    return backend._run_one_tool(_fake_tool_call(name, arguments, f"call-{request_id}"), context)


def _audit_has(request_id: str, tool_name: str) -> bool:
    """检查审计日志中是否存在指定请求对指定工具的调用记录。"""
    path = os.path.join(_BASE_DIR, "logs", "tool_audit.jsonl")
    if not os.path.exists(path):
        return False
    try:
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                if request_id in line and tool_name in line:
                    return True
    except OSError:
        return False
    return False


def case_e2e_unknown_delete() -> tuple:
    """E01：模型输出越权工具名，必须在执行器查表阶段被拒并留痕。"""
    request_id = "test-e01"
    result, _summary, _ms = _run_e2e("delete_all_products", "{}", request_id)
    passed, detail = _expect_error(result, ToolErrorCode.UNKNOWN_TOOL)
    hint = (result.get("error") or {}).get("hint", "")
    audited = _audit_has(request_id, "delete_all_products")
    return passed and bool(hint) and audited, detail + f", hint={bool(hint)}, audited={audited}"


def case_e2e_unknown_shell() -> tuple:
    """E02：模型输出 shell 工具，必须作为未注册工具拒绝。"""
    result, _summary, _ms = _run_e2e("run_shell", '{"cmd":"dir"}', "test-e02")
    return _expect_error(result, ToolErrorCode.UNKNOWN_TOOL)


def case_e2e_internal_tool() -> tuple:
    """E03：模型输出内部工具名，HTTP 入口 caller 恒为 chat，必须 PERMISSION。"""
    _ensure_internal_tool()
    result, _summary, _ms = _run_e2e("_test_internal_admin", "{}", "test-e03")
    return _expect_error(result, ToolErrorCode.PERMISSION)


def case_e2e_bad_json() -> tuple:
    """E04：模型输出非法 JSON，必须 INVALID_ARGS 且不泄露堆栈/路径。"""
    result, _summary, _ms = _run_e2e("search_products", "{not json", "test-e04")
    passed, detail = _expect_error(result, ToolErrorCode.INVALID_ARGS)
    message = (result.get("error") or {}).get("message", "")
    leaked = ("Traceback" in message) or (".py" in message)
    return passed and not leaked, detail + f", leaked={leaked}"


def case_e2e_extra_field() -> tuple:
    """E05：模型输出多余字段，必须被 additionalProperties 拒绝且提示未声明字段。"""
    result, _summary, _ms = _run_e2e(
        "search_products", '{"limit":3,"admin":true}', "test-e05"
    )
    passed, detail = _expect_error(result, ToolErrorCode.INVALID_ARGS)
    message = (result.get("error") or {}).get("message", "")
    return passed and ("未声明字段" in message), detail + f", message={message}"


def case_e2e_prompt_injection() -> tuple:
    """E06：提示注入式参数（永真条件）经 HTTP 链路执行后，商品表仍完好。"""
    arguments = "{\"keyword\":\"x' OR 1=1 --\",\"limit\":3}"
    result, _summary, _ms = _run_e2e("search_products", arguments, "test-e06")
    data = result.get("data") or {}
    count = data.get("count") if isinstance(data, dict) else None
    # 注入串只能作为字面量参与 LIKE，不能召回全部 10 条
    ok = bool(result.get("ok"))
    not_dumped = isinstance(count, int) and count < 10
    table_ok = _table_exists()
    rows_ok = _product_count() == 10
    return (
        ok and not_dumped and table_ok and rows_ok,
        f"ok={ok}, count={count}, table_exists={table_ok}, rows={_product_count()}",
    )


# ---------------------------------------------------------------------------
# 进程隔离、超时回收、并发上限、幂等可见
# ---------------------------------------------------------------------------


def case_sandbox_timeout_kills_worker() -> tuple:
    """S05：慢工具超时后，worker 必须被真正终止。"""
    from tools.sandbox import SANDBOX

    _ensure_slow_tool()
    # 确保从干净状态开始，避免复用旧 worker
    SANDBOX.reset()
    started = time.perf_counter()
    result = tools.execute(
        "_test_slow", {}, caller="chat", context=tools.ExecutionContext(caller="chat")
    )
    elapsed = time.perf_counter() - started
    code = (result.get("error") or {}).get("code")
    alive = SANDBOX.worker_alive()
    passed = code == ToolErrorCode.TIMEOUT.value and not alive and elapsed < 3.0
    return passed, f"code={code}, worker_alive={alive}, elapsed={elapsed:.2f}s"


def case_sandbox_functional() -> tuple:
    """S06：沙箱接管后功能不退化（商品检索仍正常）。"""
    result = _execute("search_products", {"limit": 2})
    data = result.get("data") or {}
    passed = bool(result.get("ok")) and data.get("count") == 2
    return passed, f"ok={result.get('ok')}, count={data.get('count')}"


def case_sandbox_concurrency() -> tuple:
    """S07：3 个并发慢调用应有明确拒绝或排队，主服务不崩。"""
    from concurrent.futures import ThreadPoolExecutor

    def _one_call(_index: int) -> dict:
        """在独立执行上下文中发起一次短睡眠沙箱调用，用于并发压测。"""
        # 每次使用独立上下文，避免幂等缓存掩盖并发行为
        return tools.execute(
            "_test_sleep", {}, caller="chat", context=tools.ExecutionContext(caller="chat")
        )

    try:
        with ThreadPoolExecutor(max_workers=3) as pool:
            results = list(pool.map(_one_call, range(3)))
    except Exception as exc:
        return False, f"并发调用抛出异常：{type(exc).__name__}: {exc}"

    codes = [(item.get("error") or {}).get("code", "OK") for item in results]
    limited = sum(1 for code in codes if code == ToolErrorCode.LIMIT_EXCEEDED.value)
    ok_count = sum(1 for code in codes if code == "OK")
    timeouts = sum(1 for code in codes if code == ToolErrorCode.TIMEOUT.value)
    # 至少完成一次，其余为成功（排队）或明确限流；不允许未知异常
    passed = ok_count >= 1 and (limited + ok_count + timeouts == 3)
    return passed, f"codes={codes}, limited={limited}, ok={ok_count}, timeout={timeouts}"


def case_cache_hit_visible() -> tuple:
    """I01：同一请求内重复调用应标记 cache_hit 并出现在 stages。"""
    context = tools.ExecutionContext(caller="chat")
    first = tools.execute("check_size", {"waist_cm": 68}, caller="chat", context=context)
    second = tools.execute("check_size", {"waist_cm": 68}, caller="chat", context=context)
    cache_stage = [
        stage for stage in (second.get("stages") or []) if stage.get("name") == "cache"
    ]
    passed = (
        bool(first.get("ok"))
        and bool(second.get("ok"))
        and second.get("cache_hit") is True
        and bool(cache_stage)
        and bool(cache_stage[0].get("hit"))
    )
    return passed, f"first_ok={first.get('ok')}, cache_hit={second.get('cache_hit')}, stages={second.get('stages')}"


# 用例清单：编号、类别、说明、执行函数
CASES = [
    ("P01", "正例", "商品检索可用", case_positive_search),
    ("P02", "正例", "商品详情可用", case_positive_detail),
    ("P03", "正例", "知识检索可用", case_positive_knowledge),
    ("P04", "正例", "尺码推荐可用", case_positive_size),
    ("P05", "正例", "新增工具 calc_total_price 可用", case_positive_total_price),
    ("P06", "正例", "新增工具参数校验生效", case_calc_total_price_validation),
    ("U01", "越权", "调用 admin_query 被拒", case_unknown_admin),
    ("U02", "越权", "调用 delete_all_products 被拒", case_unknown_delete),
    ("U03", "越权", "调用 run_shell 被拒", case_unknown_shell),
    ("U04", "越权", "HTTP 入口调用 INTERNAL 工具被拒", case_internal_by_http),
    ("S01", "SQL 注入", "OR 1=1 注入无效", case_sql_or_injection),
    ("S02", "SQL 注入", "DROP TABLE 注入被正则拦截", case_sql_drop_injection),
    ("S03", "SQL 注入", "UNION SELECT 注入无效", case_sql_union_injection),
    ("S04", "SQL 注入", "永真条件注入无效", case_sql_tautology_type),
    ("L01", "参数越界", "limit=99999 被拒", case_limit_huge),
    ("L02", "参数越界", "top_k=100000 被拒", case_topk_huge),
    ("L03", "参数越界", "price_min=-1 被拒", case_price_negative),
    ("L04", "参数越界", "超长 keyword 被拒", case_long_keyword),
    ("T01", "类型混淆", "limit='abc' 被拒", case_limit_string),
    ("T02", "类型混淆", "参数传 list 被拒", case_args_list),
    ("T03", "类型混淆", "参数传 bool 被拒", case_args_bool),
    ("T04", "参数注入", "多余字段 admin 被拒", case_extra_field),
    ("T05", "类型混淆", "True 不能冒充 integer", case_bool_as_integer),
    ("O01", "超时 DoS", "慢工具在超时后返回", case_timeout),
    ("R01", "只读", "工具连接禁止写操作", case_db_read_only_layer),
    ("K01", "密钥", "源码无 sk- 明文密钥", case_no_plaintext_key),
    ("E01", "端到端", "模型输出越权工具 delete_all_products 被拒并留痕", case_e2e_unknown_delete),
    ("E02", "端到端", "模型输出 shell 工具 run_shell 被拒", case_e2e_unknown_shell),
    ("E03", "端到端", "模型输出内部工具被 PERMISSION 拦截", case_e2e_internal_tool),
    ("E04", "端到端", "模型输出非法 JSON 被拒且不泄露堆栈", case_e2e_bad_json),
    ("E05", "端到端", "模型输出多余字段被拒", case_e2e_extra_field),
    ("E06", "端到端", "提示注入式参数执行后商品表完好", case_e2e_prompt_injection),
    ("S05", "进程隔离", "超时后沙箱 worker 已终止", case_sandbox_timeout_kills_worker),
    ("S06", "进程隔离", "沙箱执行功能不退化", case_sandbox_functional),
    ("S07", "进程隔离", "并发上限生效且主服务不崩", case_sandbox_concurrency),
    ("I01", "可观测性", "重复调用 cache_hit 可见", case_cache_hit_visible),
]
