"""樱町制服馆智能购物助手 - Flask 后端服务。

本次改造的核心：
    1. Agent 工具调用循环：首轮非流式获取 tool_calls → 执行工具 →
       携结果再次请求 → 最终答案以 SSE 分片回传（最多 3 轮）；
    2. 补齐前端已调用但此前不存在的 /api/status、/api/products、/api/guide；
    3. API Key 只由后端读取（DEEPSEEK_API_KEY 环境变量，或本机用户保存的同名环境变量），
       不从 HTTP 请求、前端或项目配置文件读取，也不硬编码；
    4. 无 Key / 模型异常 / 模型不支持 tools 时均有可运行的降级路径。

启动：
    $env:DEEPSEEK_API_KEY="sk-..."   # PowerShell
    python app.py
"""

from __future__ import annotations

import datetime
import json
import os
import platform
import re
import sqlite3
import threading
import time

from flask import Flask, Response, jsonify, request, stream_with_context

from openai import (
    APIConnectionError,
    APIStatusError,
    AuthenticationError,
    OpenAI,
    RateLimitError,
)

import tools
from product import search_all_shops, search_headers
from rag_memory_test import search_vector_database

# ---------------------------------------------------------------------------
# 路径与基础配置
# ---------------------------------------------------------------------------

# 项目根目录：所有相对资源都以它为基准，避免从其他目录启动时读不到文件
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# Flask 静态目录指向 frontend，这样 app.py 在 5000 端口也能直接提供页面
app = Flask(
    __name__,
    static_folder=os.path.join(BASE_DIR, "frontend"),
    static_url_path="",
)

MODEL_NAME = "deepseek-flash"
API_BASE_URL = "https://api.deepseek.com"

# 是否启用工具调用（可用环境变量一键回退到旧行为）
USE_TOOL_CALLING = os.environ.get("USE_TOOL_CALLING", "1") != "0"

# 从本地 key.json 读取凭据（{"api_key": "xxx-xxx-xxx"}），不读取环境变量。
_KEY_FILE = os.path.join(BASE_DIR, "key.json")

def _load_api_key() -> str:
    """读取 key.json 中的 api_key；文件缺失或解析失败时返回空串（走本地兜底）。"""
    try:
        with open(_KEY_FILE, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return ""
    if not isinstance(data, dict):
        return ""
    return str(data.get("api_key") or "").strip()


API_KEY = _load_api_key()

# 有 Key 才创建客户端；没有 Key 时聊天走本地检索兜底，保证页面不白屏
client = OpenAI(api_key=API_KEY, base_url=API_BASE_URL) if API_KEY else None

# 读取配置文件与店铺介绍（用绝对路径，避免 cwd 影响）
with open(os.path.join(BASE_DIR, "config.yaml"), encoding="utf-8") as _f:
    CONFIG = _f.read()
with open(os.path.join(BASE_DIR, "introduction.md"), encoding="utf-8") as _f:
    INTRODUCTION = _f.read()

# 启动时读取一次 SQLite 结构；商品明细改由工具按需查询
SQLITE_HEADERS = search_headers()

# 进程内会话历史（演示场景足够；生产建议换 Redis/数据库）
# 每条消息含本地时间标签 timestamp（Unix 秒），该标签仅用于本地归档判断，
# 在 _build_messages 中会被剥离，不会发送给 AI 模型。
SESSIONS: dict[str, list[dict]] = {}

# 历史归档：超过该天数的历史消息会被交给 AI 提取用户习惯
HISTORY_MAX_AGE_DAYS = 30
HISTORY_ARCHIVE_FILE = os.path.join(BASE_DIR, "history_achieve.txt")
_ARCHIVE_LOCK = threading.Lock()
# 已归档消息指纹，避免前端重复携带旧历史时被重复提取
_ARCHIVED_SIGNATURES: set[tuple[str, str, float]] = set()

# 工具循环最大轮数：防止模型无限调用工具消耗资源
MAX_TOOL_ROUNDS = 3

# 知识文件 → source 标识（必须与前端 SOURCE_LABELS 的三键一致）
_FILE_TO_SOURCE = {
    "suggestions.md": "suggestions",
    "after_sale.md": "after_sales",
    "attention.md": "product_notes",
}

# 优先级中文说明：config.yaml 只给了键名，这里补充面向用户的解释
_PRIORITY_DESC = {
    "Config": "场景与角色设定，冲突时以它为准",
    "SQLite": "结构化商品主数据（编号、价格、尺码）",
    "Vector_Database": "搭配建议、售后与商品注意事项",
    "Introduction": "店铺介绍与尺码对照说明",
    "role为user的内容": "当前用户对话内容，优先级最低",
}


# ---------------------------------------------------------------------------
# 跨域（CORS）：前端可由 webui.py 在 5001 提供，后端在 5000
# ---------------------------------------------------------------------------

CORS_ALLOW_METHODS = "GET, POST, OPTIONS"
CORS_ALLOW_HEADERS = "Content-Type, Authorization"
CORS_MAX_AGE = "86400"


def _apply_cors_headers(response):
    """给任意响应对象补上跨域头（普通 JSON 与 SSE 流式响应共用）。"""
    origin = request.headers.get("Origin", "")
    # 本地开发场景回显来源；无 Origin 时用 *
    response.headers["Access-Control-Allow-Origin"] = origin if origin else "*"
    response.headers["Vary"] = "Origin"
    response.headers["Access-Control-Allow-Methods"] = CORS_ALLOW_METHODS
    response.headers["Access-Control-Allow-Headers"] = CORS_ALLOW_HEADERS
    response.headers["Access-Control-Max-Age"] = CORS_MAX_AGE
    return response


@app.after_request
def add_cors_headers(response):
    """统一为所有响应补 CORS 头。"""
    return _apply_cors_headers(response)


@app.route("/api/<path:_path>", methods=["OPTIONS"])
def cors_preflight(_path):
    """统一处理 /api/* 的 OPTIONS 预检请求。"""
    return ("", 204)


# ---------------------------------------------------------------------------
# 数据接口辅助函数
# ---------------------------------------------------------------------------

# 向量库探测结果缓存：避免每次 /api/status 都打开 Chroma
_VECTOR_CACHE = {"at": 0.0, "collections": [], "count": 0, "engine": "fallback"}
_VECTOR_LOCK = threading.Lock()


def _probe_vector_store() -> dict:
    """探测 Chroma 是否可用，返回引擎名、集合列表与文档总数。

    任何异常都降级为 fallback，绝不让状态接口 500。
    结果缓存 30 秒，减少磁盘访问。
    """
    now = time.time()
    # 缓存命中直接返回，缩短前端轮询开销
    if now - _VECTOR_CACHE["at"] < 30:
        return _VECTOR_CACHE
    with _VECTOR_LOCK:
        # 双重检查，避免并发重复探测
        if now - _VECTOR_CACHE["at"] < 30:
            return _VECTOR_CACHE
        engine = "fallback"
        collections: list[str] = []
        total = 0
        try:
            import chromadb

            chroma_client = chromadb.PersistentClient(path=os.path.join(BASE_DIR, "chroma_db"))
            for collection in chroma_client.list_collections():
                collections.append(collection.name)
                total += int(collection.count())
            # 三个集合齐全才认为向量链路完整
            required = {"suggestions", "after_sales", "product_notes"}
            engine = "chromadb" if required.issubset(set(collections)) else "fallback"
        except Exception:
            engine = "fallback"
            collections = []
            total = 0
        _VECTOR_CACHE.update(
            {"at": now, "collections": collections, "count": total, "engine": engine}
        )
        return _VECTOR_CACHE


def _load_products() -> list[dict]:
    """从 SQLite 读取全部商品并转成前端契约要求的结构。"""
    rows = search_all_shops()
    headers = SQLITE_HEADERS
    products = []
    for row in rows:
        record = dict(zip(headers, row))
        # style 字段按顿号/逗号拆分，供前端渲染风格标签
        style_text = str(record.get("style") or "")
        record["style_tags"] = [
            part.strip()
            for part in style_text.replace("，", "、").replace("/", "、").split("、")
            if part.strip()
        ]
        products.append(record)
    return products


def _load_knowledge_docs() -> list[dict]:
    """读取 vector_text/*.md，按行拆成知识条目。"""
    docs = []
    for filename, source in _FILE_TO_SOURCE.items():
        path = os.path.join(BASE_DIR, "vector_text", filename)
        if not os.path.exists(path):
            continue
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                text = line.strip()
                # 空行跳过；标题行保留，作为条目内容的一部分
                if text:
                    docs.append({"source": source, "document": text})
    return docs


def _load_memory_priority() -> list[dict]:
    """从 config.yaml 解析 memory_priority.priority，生成前端所需数组。

    不引入 PyYAML 依赖，按缩进解析这一小段固定结构；
    解析失败时返回空数组，前端会显示为空但不报错。
    """
    priorities = []
    in_block = False
    for line in CONFIG.splitlines():
        # 定位到 priority: 行后开始读取子项
        if line.strip() == "priority:":
            in_block = True
            continue
        if not in_block:
            continue
        # 子项缩进为 6 个空格；遇到更浅的缩进说明块结束
        match = re.match(r"^ {6}([^:]+):\s*(\d+)\s*$", line)
        if match:
            name = match.group(1).strip()
            level = int(match.group(2))
            priorities.append(
                {
                    "level": level,
                    "name": name,
                    "desc": _PRIORITY_DESC.get(name, "业务记忆片段"),
                }
            )
        elif line.strip() and not line.startswith(" "):
            break
    # 按优先级数字升序（0 最高）
    priorities.sort(key=lambda item: item["level"])
    return priorities


def _guide_payload() -> dict:
    """构造尺码指南。

    尺码表直接以 introduction.md 为真值来源硬编码为结构化常量，
    避免解析自然语言表格出错；文档更新时同步修改这里。
    """
    skirt_sizes = [
        {"size": "XS", "waist": "58—62cm", "weight": "40kg 以内", "height": "150—155cm"},
        {"size": "S", "waist": "62—66cm", "weight": "40—45kg", "height": "155—160cm"},
        {"size": "M", "waist": "66—70cm", "weight": "45—50kg", "height": "160—165cm"},
        {"size": "L", "waist": "70—74cm", "weight": "50—55kg", "height": "165—170cm"},
        {"size": "XL", "waist": "74—78cm", "weight": "55—60kg", "height": "170—175cm"},
    ]
    top_sizes = [
        {"size": "XS", "shoulder": "37cm", "chest": "86cm", "length": "40cm"},
        {"size": "S", "shoulder": "38cm", "chest": "90cm", "length": "42cm"},
        {"size": "M", "shoulder": "39cm", "chest": "94cm", "length": "43cm"},
        {"size": "L", "shoulder": "40cm", "chest": "98cm", "length": "44cm"},
        {"size": "XL", "shoulder": "41cm", "chest": "102cm", "length": "45cm"},
    ]
    return {
        "guide": {
            "skirt_sizes": skirt_sizes,
            "top_sizes": top_sizes,
            "craft_note": "部分制服采用压褶高温定型工艺，裙褶锋利规整；裙子使用日本进口 YKK 滑扣，方便穿脱与调节。",
            "skirt_tip": "裙子腰围支持上下约 2cm 调节；腰臀差较大建议选大一码。",
        },
        "knowledge_docs": _load_knowledge_docs(),
    }


# ---------------------------------------------------------------------------
# 三个补齐接口（严格对齐 frontend/app.js 的数据契约）
# ---------------------------------------------------------------------------


@app.get("/api/status")
def api_status():
    """返回前端 renderArchitecture 所需的全部字段。"""
    vector = _probe_vector_store()
    # 商品数量从 SQLite 实时统计，避免与数据库不一致
    product_count = len(search_all_shops())
    # 向量模型加载状态：首次预热完成后为 True
    vector_state = tools.knowledge_tools.vector_status()
    return jsonify(
        {
            "model": MODEL_NAME,
            "rag_engine": vector["engine"],
            "product_count": product_count,
            "product_source": "SQLite shop.db",
            "vector_collections": vector["collections"],
            "vector_doc_count": vector["count"],
            "has_openai_sdk": True,
            "has_api_key": bool(API_KEY),
            "memory_priority": _load_memory_priority(),
            # 解释器与 SQLite 版本：现场解释“为什么 Chroma 可用/降级”
            "python_version": platform.python_version(),
            "sqlite_version": sqlite3.sqlite_version,
            "vector_ready": bool(vector_state["ready"]),
        }
    )


@app.get("/api/test-report")
def api_test_report():
    """解析 security_tests/report.md，返回结构化测试报告。

    前端「工具验证」页只展示该接口的数据，不在前端写死通过率。
    """
    report_path = os.path.join(BASE_DIR, "security_tests", "report.md")
    if not os.path.exists(report_path):
        return (
            jsonify(
                {
                    "error": "测试报告不存在",
                    "hint": "请先运行 python security_tests/run_all.py 生成 report.md",
                }
            ),
            404,
        )

    generated_at = ""
    total = 0
    passed = 0
    cases = []
    try:
        with open(report_path, encoding="utf-8") as handle:
            lines = handle.readlines()
    except OSError as exc:
        return jsonify({"error": f"读取测试报告失败：{exc}"}), 500

    for line in lines:
        text = line.strip()
        # 解析执行时间
        match = re.match(r"^-\s*执行时间：(.+)$", text)
        if match:
            generated_at = match.group(1).strip()
            continue
        # 解析 “**X/Y 通过**”
        match = re.search(r"\*\*(\d+)/(\d+)\s*通过\*\*", text)
        if match:
            passed = int(match.group(1))
            total = int(match.group(2))
            continue
        # 解析表格行：| 编号 | 类别 | 用例 | 结果 | 详情 |
        if text.startswith("|") and not re.match(r"^\|[\s\-:|]+\|$", text):
            cells = [cell.strip() for cell in text.strip("|").split("|")]
            if len(cells) >= 5 and cells[0] not in ("编号",):
                cases.append(
                    {
                        "id": cells[0],
                        "category": cells[1],
                        "name": cells[2],
                        "status": cells[3],
                        "detail": "|".join(cells[4:]).strip().replace("\\|", "|"),
                    }
                )

    pass_rate = round((passed / total) * 100, 1) if total else 0.0
    return jsonify(
        {
            "generated_at": generated_at,
            "total": total,
            "passed": passed,
            "failed": max(total - passed, 0),
            "pass_rate": pass_rate,
            "cases": cases,
        }
    )


@app.get("/api/products")
def api_products():
    """返回商品目录（含 style_tags）。"""
    return jsonify({"products": _load_products()})


@app.get("/api/guide")
def api_guide():
    """返回尺码表、工艺说明与知识库原文。"""
    return jsonify(_guide_payload())


# ---------------------------------------------------------------------------
# 消息构造
# ---------------------------------------------------------------------------


def _normalize_timestamp(value) -> float:
    """把本地时间标签统一为 Unix 秒；缺失或非法时返回当前时间。"""
    if isinstance(value, (int, float)):
        ts = float(value)
        return ts / 1000.0 if ts > 1e11 else ts
    if isinstance(value, str):
        text = value.strip()
        if text:
            try:
                ts = float(text)
                return ts / 1000.0 if ts > 1e11 else ts
            except ValueError:
                try:
                    return datetime.datetime.fromisoformat(
                        text.replace("Z", "+00:00")
                    ).timestamp()
                except ValueError:
                    pass
    return time.time()


def _format_timestamp(value) -> str:
    """把时间标签转成可读字符串，用于归档记录。"""
    try:
        return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(_normalize_timestamp(value)))
    except (OverflowError, OSError, ValueError):
        return "未知时间"


def _sanitize_history(history) -> list[dict]:
    """把前端传来的历史裁剪为模型可接受的最小结构。

    只保留 user/assistant 且有文本内容的消息，单条截断到 2000 字符。
    本地最多读取最近 200 条用于归档判断，发送给模型时再裁剪为最近 10 条。
    每条消息附带本地时间标签 timestamp，仅供本地归档使用，
    _build_messages 会将其剥离后再发送给模型。
    """
    cleaned = []
    if not isinstance(history, list):
        return cleaned
    for item in history[-200:]:
        if not isinstance(item, dict):
            continue
        role = item.get("role")
        content = item.get("content")
        if role not in ("user", "assistant") or not isinstance(content, str):
            continue
        cleaned.append(
            {
                "role": role,
                "content": content[:2000],
                "timestamp": _normalize_timestamp(
                    item.get("timestamp", item.get("time"))
                ),
            }
        )
    return cleaned


def _extract_habits_with_ai(old_history: list[dict]) -> str:
    """让 AI 从旧历史中提取用户习惯；模型不可用时退回本地摘要。"""
    lines = []
    for item in old_history:
        role_label = "用户" if item.get("role") == "user" else "助手"
        lines.append(
            f"[{_format_timestamp(item.get('timestamp'))}] {role_label}: {item.get('content', '')}"
        )
    transcript = "\n".join(lines)

    if client is not None:
        try:
            response = client.chat.completions.create(
                model=MODEL_NAME,
                messages=[
                    {
                        "role": "system",
                        "content": (
                            "你是用户画像分析助手。请阅读以下历史对话，提取用户长期习惯，"
                            "包括购物偏好、尺码、预算、风格喜好、常问问题等，"
                            "输出简洁的中文要点列表，不要编造未出现的信息。"
                        ),
                    },
                    {"role": "user", "content": transcript},
                ],
                temperature=0.3,
            )
            text = (response.choices[0].message.content or "").strip()
            if text:
                return text
        except Exception:
            pass

    # 无 Key 或模型调用失败时的本地兜底摘要
    user_messages = [
        str(item.get("content", ""))
        for item in old_history
        if item.get("role") == "user"
    ]
    if not user_messages:
        return "（旧历史中没有用户发言）"
    excerpt = "\n".join(f"- {msg[:100]}" for msg in user_messages[-10:])
    return f"（模型不可用，使用离线摘要）历史用户提问节选：\n{excerpt}"


def _achive_and_extract_old_history(history: list[dict]) -> list[dict]:
    """把距离今天超过一个月的历史交给 AI 提取习惯并写入 history_achieve.txt，

    返回保留在会话中的近期历史与整个 history_achieve.txt 内容（包括刚写入的部分）
    合并后的列表。归档内容以 role="archive" 条目附在末尾，仅本地使用，
    _sanitize_history 会将其过滤，不会发送给 AI 模型。归档失败不影响正常对话。
    """
    cutoff = time.time() - HISTORY_MAX_AGE_DAYS * 86400
    old_messages = [
        item
        for item in history
        if _normalize_timestamp(item.get("timestamp")) < cutoff
    ]
    recent = [
        item
        for item in history
        if _normalize_timestamp(item.get("timestamp")) >= cutoff
    ]
    if not old_messages:
        return history

    # 过滤已归档过的消息，避免重复提取
    pending = []
    for item in old_messages:
        signature = (
            str(item.get("role")),
            str(item.get("content")),
            round(_normalize_timestamp(item.get("timestamp")), 3),
        )
        if signature in _ARCHIVED_SIGNATURES:
            continue
        pending.append((signature, item))

    if pending:
        pending_messages = [item for _, item in pending]
        habits = _extract_habits_with_ai(pending_messages)
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        entry = (
            f"\n===== {stamp} 归档（{len(pending_messages)} 条超过一个月的历史）=====\n"
            f"{habits}\n"
        )

        with _ARCHIVE_LOCK:
            try:
                is_new = not os.path.exists(HISTORY_ARCHIVE_FILE)
                with open(
                    HISTORY_ARCHIVE_FILE, "a" if not is_new else "w", encoding="utf-8"
                ) as handle:
                    if is_new:
                        handle.write("# 用户习惯归档（来自超过一个月的 history）\n")
                    handle.write(entry)
            except OSError:
                # 磁盘写入失败只记录，不影响对话主流程
                pass
            else:
                for signature, _ in pending:
                    _ARCHIVED_SIGNATURES.add(signature)

    # 读取整个归档文件（包含刚写入的内容）
    archive_text = ""
    try:
        with open(HISTORY_ARCHIVE_FILE, encoding="utf-8") as handle:
            archive_text = handle.read()
    except OSError:
        archive_text = ""

    combined = list(recent)
    if archive_text:
        combined.append(
            {
                "role": "archive",
                "content": archive_text,
                "timestamp": time.time(),
            }
        )
    return combined


def _build_messages(query: str, history: list[dict[str, str]], use_rag: bool, tool_mode: bool):
    """构造发送给模型的 messages。

    tool_mode=True 时不再把整张 SQLite 表塞进 prompt（改由工具按需查询），
    这既降低 token 成本，也让“工具调用”成为真实的数据通路。
    """
    messages: list[dict[str, str]] = [
        {"role": "system", "content": f"[Config]{CONFIG}"},
        {
            "role": "system",
            "content": (
                "你可以调用工具获取店铺数据。规则：\n"
                "1) 商品检索用 search_products；查看单个编号用 get_product_detail；\n"
                "2) 搭配、售后、商品注意事项用 search_knowledge；尺码推荐用 check_size；\n"
                "3) 工具返回 ok=false 时，读懂 error.hint 后修正参数再试，不要编造数据；\n"
                "4) 店铺只卖 JK 制服，与本店无关的问题礼貌拒绝；\n"
                "5) 如果 search_products 返回 ok=true 且 count=0，说明当前条件没有匹配商品："
                "立即停止调用工具，如实告知用户没有符合条件的商品，并询问是否放宽颜色、品类或预算；"
                "禁止擅自放宽条件后反复搜索；\n"
                "6) 最终回答只能用自然语言或 Markdown，严禁输出 <|DSML|>、tool_calls、"
                "invoke/parameter 等内部工具调用标记。"
            ),
        },
        {
            "role": "system",
            "content": f"SQLite 商品表字段：{SQLITE_HEADERS}。商品明细请通过工具查询，不要臆测。",
        },
        {"role": "system", "content": f"[Introduction]{INTRODUCTION}"},
    ]
    # 旧路径仍保留 RAG 文本注入，用于工具关闭或模型不支持 tools 的降级场景
    if use_rag and not tool_mode:
        messages.append(
            {
                "role": "system",
                "content": f"[Vector_Database]{search_vector_database(query)}",
            }
        )
    # 历史记录放在系统提示之后、当前问题之前
    # 剥离本地时间标签，只把 role/content 发送给 AI 模型
    messages.extend(
        {"role": item["role"], "content": item["content"]}
        for item in history[-10:]
        if isinstance(item, dict)
        and item.get("role") in ("user", "assistant")
        and isinstance(item.get("content"), str)
    )
    messages.append({"role": "user", "content": query})
    return messages


# ---------------------------------------------------------------------------
# SSE 工具与工具执行
# ---------------------------------------------------------------------------


def _sse(event: str, payload: dict) -> str:
    """把事件序列化成 SSE 帧。"""
    data = json.dumps(payload, ensure_ascii=False)
    return f"event: {event}\ndata: {data}\n\n"


# 模型输出中可能夹带 HTML 标签或内部工具协议标记：统一只保留文字
_HTML_TAG_RE = re.compile(r"</?[a-zA-Z][^>]*>")
# DeepSeek 内部工具标记，例如 <|DSML|...>、<||DSML|| ...>、全角 <｜DSML｜...>。
# 某些网关或渲染层会在尖括号、竖线和 DSML 之间插入空白，因此一并覆盖。
_PROTOCOL_START_RE = re.compile(
    r"[<＜]\s*[|｜](?:\s*[|｜])?\s*(?:DSML|tool)", re.IGNORECASE
)
_PROTOCOL_TAG_RE = re.compile(r"</?\s*[|｜][^>]*>")


def _has_protocol(text: str) -> bool:
    """是否包含 DeepSeek 内部工具协议标记。"""
    return bool(_PROTOCOL_START_RE.search(str(text or "")))


def _strip_html(text: str) -> str:
    """删除 HTML 标签与工具协议标记，保留自然语言。

    背景：模型在工具轮数耗尽时可能把 `<|DSML|...>` 内部标记当正文输出。
    一旦检测到协议标记，直接截断到标记之前，避免把参数片段（如 100）留在页面上；
    之后再去掉普通 HTML 标签。流式 delta 由前端做同样清洗。
    """
    cleaned = str(text or "")
    # 先按协议标记截断：保留标记前的自然语言，丢弃标记及之后的内部内容
    marker = _PROTOCOL_START_RE.search(cleaned)
    if marker:
        cleaned = cleaned[: marker.start()]
    cleaned = _HTML_TAG_RE.sub("", cleaned)
    cleaned = _PROTOCOL_TAG_RE.sub("", cleaned)
    return cleaned.strip()


def _run_one_tool(tool_call, context: "tools.ExecutionContext"):
    """执行一个 tool_call，返回 (结果字典, 参数摘要, 耗时毫秒)。

    参数解析失败时构造一个必然校验失败的参数，让执行器统一给出
    INVALID_ARGS，而不是在这里漏出 JSON 解析堆栈。
    """
    name = tool_call.function.name
    raw_arguments = tool_call.function.arguments
    started = time.perf_counter()
    try:
        args = json.loads(raw_arguments) if raw_arguments else {}
    except Exception:
        # 非法 JSON 作为非对象传入，执行器会返回固定的参数错误
        args = {"__parse_error__": str(raw_arguments)[:120]}
    result = tools.execute(name, args, caller="chat", context=context)
    duration_ms = int((time.perf_counter() - started) * 1000)
    summary = tools.audit.summarize(args, limit=120)
    return result, summary, duration_ms


def _retrieval_payload(name: str, result: dict, duration_ms: int) -> dict | None:
    """把知识/商品检索结果转换成前端已有的 retrieval 事件格式。"""
    if not result.get("ok"):
        return None
    data = result.get("data") or {}
    if name == "search_knowledge":
        items = data.get("items") if isinstance(data, dict) else []
        return {
            "engine": data.get("engine", "fallback") if isinstance(data, dict) else "fallback",
            "items": items or [],
            "product_count": len(search_all_shops()),
            "duration_ms": duration_ms,
            "tool": name,
        }
    if name == "search_products":
        items = data.get("items") if isinstance(data, dict) else []
        # 商品结果转成轨迹条目，便于前端展示“命中商品”
        hits = [
            {
                "source": "products",
                "document": f"{item.get('product_id')} {item.get('name')} · ¥{item.get('price')}",
                "similarity": 1.0,
            }
            for item in (items or [])
        ]
        return {
            "engine": "sqlite",
            "items": hits,
            "product_count": data.get("count", len(hits)) if isinstance(data, dict) else len(hits),
            "duration_ms": duration_ms,
            "tool": name,
        }
    return None


def _emit_text_as_delta(text: str, emit) -> None:
    """把一次性返回的文本切成小片，模拟流式效果。

    用途：模型首轮直接回答（未调用工具）时，仍让前端逐字显示。
    """
    if not text:
        return
    # 每片 24 个字符，兼顾流畅与 SSE 帧数量
    for index in range(0, len(text), 24):
        emit("delta", {"delta": text[index : index + 24]})


def _is_tools_unsupported(exc: Exception) -> bool:
    """判断异常是否属于“模型/接口不支持 tools”。"""
    text = str(exc).lower()
    return "tool" in text and ("unsupported" in text or "not support" in text or "invalid" in text)


def _friendly_model_error(exc: Exception) -> str:
    """把模型异常翻译成可读原因，便于前端提示与用户排查。"""
    if isinstance(exc, AuthenticationError):
        return "API Key 无效或已过期，请检查 DEEPSEEK_API_KEY"
    if isinstance(exc, RateLimitError):
        return "调用频率超限或余额不足，请稍后重试"
    if isinstance(exc, APIConnectionError):
        return "无法连接 DeepSeek 服务，请检查网络或代理"
    if isinstance(exc, APIStatusError):
        return f"DeepSeek 接口返回异常状态 {exc.status_code}"
    return f"模型调用失败：{type(exc).__name__}"


def _is_empty_search(name: str, result: dict) -> bool:
    """判断是否为“查询成功但零命中”的商品检索。"""
    data = result.get("data")
    return (
        name == "search_products"
        and bool(result.get("ok"))
        and isinstance(data, dict)
        and data.get("count") == 0
    )


def _tool_fallback_answer(name: str, args: dict, result: dict) -> str:
    """工具轮数用尽或零命中时，用确定性文案收尾。

    设计原因：
        模型在拿不到结果时可能反复调用工具；如果最终再发一次不带 tools 的
        请求，模型会把 `<|DSML|...>` 内部标记当正文输出。这里直接根据最后一次
        工具结果生成自然语言，不再请求模型，从根上避免协议泄露。
    """
    if not result.get("ok"):
        hint = (result.get("error") or {}).get("hint") or "请稍后重试"
        return f"工具查询没有成功：{hint}。"

    data = result.get("data")
    if name == "search_products" and isinstance(data, dict):
        if data.get("count") == 0:
            # 把用户给出的条件回显出来，便于其决定是否放宽
            conditions = []
            if args.get("color"):
                conditions.append(f"颜色={args['color']}")
            if args.get("product_type"):
                conditions.append(f"品类={args['product_type']}")
            if args.get("price_max") is not None:
                conditions.append(f"预算≤{args['price_max']}元")
            condition_text = "、".join(conditions) or "当前条件"
            return (
                f"目前没有符合这个条件的商品（{condition_text}）。"
                "可以放宽颜色、品类或预算后再试。"
            )
        items = data.get("items") or []
        if items:
            names = "、".join(
                f"{item.get('product_id')} {item.get('name')}（¥{item.get('price')}）"
                for item in items[:3]
            )
            return f"我查到这些合适的款式：{names}。"

    if name == "get_product_detail" and isinstance(data, dict) and data.get("product"):
        product = data["product"]
        return (
            f"{product.get('product_id')} {product.get('name')} 售价 ¥{product.get('price')}，"
            f"面料{product.get('material')}，风格是{product.get('style')}。"
        )

    if name == "check_size" and isinstance(data, dict):
        return (
            f"按{data.get('basis', '你提供的数据')}推荐裙子 {data.get('skirt_size', 'M')} 码。"
            f"{data.get('note', '')}"
        )

    if name == "calc_total_price" and isinstance(data, dict):
        return f"按你给出的商品编号，合计金额为 ¥{data.get('total')}。"

    if name == "search_knowledge" and isinstance(data, dict):
        items = data.get("items") or []
        if items:
            return f"根据店铺说明：{str(items[0].get('document', ''))[:160]}"

    if isinstance(data, dict):
        return "查询结果：" + json.dumps(data, ensure_ascii=False)[:200]
    return "我已查询完店铺数据，但没有拿到可展示的结果，请换个条件再试。"


def _tool_stage(messages: list, emit, context, force_tool: bool) -> tuple:
    """执行工具调用循环。

    返回 (answer, used_tools)。answer 始终为可直接展示的文本：
        - 模型主动给出最终回答时直接使用；
        - 商品检索零命中时立即用确定性文案收尾，阻止模型继续放宽条件重试；
        - 工具轮数用尽时用最后一次工具结果生成兜底文案，不再发起无 tools 的
          收尾请求（该请求会导致 `<|DSML|...>` 标记泄露）。
    """
    used_tools = False
    last_call = None
    for round_index in range(MAX_TOOL_ROUNDS):
        # 第一轮可强制工具（仅测试演示用），之后交回 auto
        tool_choice = "required" if (force_tool and round_index == 0) else "auto"
        response = client.chat.completions.create(
            model=MODEL_NAME,
            messages=messages,
            temperature=0.7,
            stream=False,
            tools=tools.to_openai_tools(),
            tool_choice=tool_choice,
        )
        message = response.choices[0].message
        tool_calls = getattr(message, "tool_calls", None) or []

        # 没有工具调用：模型已经给出最终回答
        if not tool_calls:
            content = message.content or ""
            # 模型偶尔会把内部工具协议当正文输出，直接替换为可读兜底
            if _has_protocol(content):
                return "抱歉，本次查询没有返回可用结果，请换个条件再试。", used_tools
            return content, used_tools

        used_tools = True
        # 把 assistant 的 tool_calls 原样回填，保持协议完整
        assistant_entry = {
            "role": "assistant",
            "content": message.content or "",
            "tool_calls": [
                {
                    "id": call.id,
                    "type": "function",
                    "function": {
                        "name": call.function.name,
                        "arguments": call.function.arguments,
                    },
                }
                for call in tool_calls
            ],
        }
        if getattr(message, "reasoning_content", None):
            assistant_entry["reasoning_content"] = message.reasoning_content
        messages.append(assistant_entry)

        for call in tool_calls:
            name = call.function.name
            # 解析一份参数供兜底文案使用；解析失败时保持空对象
            try:
                call_args = json.loads(call.function.arguments) if call.function.arguments else {}
            except Exception:
                call_args = {}
            # 事件 1：工具即将执行，参数摘要截断到 120 字符
            emit(
                "tool_call",
                {
                    "id": call.id,
                    "name": name,
                    "args_preview": (call.function.arguments or "")[:120],
                },
            )
            result, summary, duration_ms = _run_one_tool(call, context)
            error = result.get("error") or {}
            # 结果摘要：成功取数据前 80 字，失败取可读错误
            result_summary = (
                tools.audit.summarize(result.get("data"), limit=80)
                if result.get("ok")
                else str(error.get("message", ""))[:80]
            )
            # 事件 2：工具执行完成，成功/被拒都带状态码
            emit(
                "tool_result",
                {
                    "id": call.id,
                    "name": name,
                    "ok": bool(result.get("ok")),
                    "code": error.get("code", ""),
                    "duration_ms": duration_ms,
                    "summary": summary,
                    "result_summary": result_summary,
                    "truncated": bool(result.get("truncated")),
                    # 阶段明细与幂等标记：前端只渲染，不自行推测
                    "stages": result.get("stages") or [],
                    "cache_hit": bool(result.get("cache_hit")),
                    "timeout_kind": result.get("timeout_kind", ""),
                },
            )
            # 事件 3：检索类工具额外补发 retrieval，让前端轨迹面板显示命中
            retrieval = _retrieval_payload(name, result, duration_ms)
            if retrieval:
                emit("retrieval", retrieval)
            # 工具结果必须以字符串形式回填给模型
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": call.id,
                    "content": json.dumps(result, ensure_ascii=False),
                }
            )
            last_call = (name, call_args, result)
            # 零命中立即收尾：不再让模型反复放宽条件、耗尽轮数后泄露 DSML
            if _is_empty_search(name, result):
                return _tool_fallback_answer(name, call_args, result), used_tools
    # 轮数用尽：用最后一次工具结果确定性收尾，绝不再发不带 tools 的请求
    if last_call is not None:
        name, args, result = last_call
        return _tool_fallback_answer(name, args, result), used_tools
    return "我已查询完店铺数据，但没有拿到可展示的结果，请换个条件再试。", used_tools


def _stream_final(messages: list, emit) -> str:
    """不带工具、以流式方式产出最终答案，返回完整文本。"""
    collected = []
    response = client.chat.completions.create(
        model=MODEL_NAME,
        messages=messages,
        temperature=0.7,
        stream=True,
    )
    for chunk in response:
        # 兼容不同 SDK 版本：部分 chunk 的 choices 为空
        choices = getattr(chunk, "choices", None) or []
        if not choices:
            continue
        delta = getattr(choices[0].delta, "content", None)
        if delta:
            collected.append(delta)
            emit("delta", {"delta": delta})
    return "".join(collected)


# ---------------------------------------------------------------------------
# 本地兜底回答（无 Key / 模型不可用）
# ---------------------------------------------------------------------------


# 本地意图路由使用的确定性正则（顺序即优先级）
_WAIST_RE = re.compile(r"腰围\s*(\d{2,3})")
_HEIGHT_RE = re.compile(r"身高\s*(\d{2,3})")
_WEIGHT_RE = re.compile(r"体重\s*(\d{2,3})")
_PRODUCT_ID_RE = re.compile(r"JK\d{3}", re.IGNORECASE)
_AFTER_SALE_RE = re.compile(r"质量|售后|退换|保养|起球|缩水|异味|清洗|气味|色差|线头")
_PRODUCT_HINT_RE = re.compile(
    r"推荐|有没有|想买|商品|款式|颜色|价格|预算|水手服|百褶裙|裙子|上衣|开衫|制服|"
    r"蓝|黑|粉|白|灰|红|绿|黄"
)
# 预算：必须带“元/以内/以下/封顶/不超过/预算”，避免把 JK008 误判成预算
_BUDGET_PATTERNS = [
    re.compile(r"(?:预算\s*)?(\d{2,4})\s*元?\s*(?:以内|以下|之内|封顶)"),
    re.compile(r"不超过\s*(\d{2,4})\s*元?"),
    re.compile(r"预算\s*(\d{2,4})\s*元?"),
]
# 颜色候选按长度降序，保证“蓝白色”优先于“蓝”
_COLOR_TERMS = [
    "蓝白色",
    "浅蓝色",
    "浅蓝",
    "蓝色",
    "蓝白",
    "黑色",
    "白色",
    "粉色",
    "灰色",
    "红色",
    "绿色",
    "黄色",
    "蓝",
    "黑",
    "白",
    "粉",
    "灰",
    "红",
    "绿",
    "黄",
]
# 品类候选按长度降序，保证“水手服”优先于“水手”
_CATEGORY_TERMS = ["水手服", "百褶裙", "水手", "制服", "半裙", "裙子", "上衣", "开衫"]


def _extract_product_filters(query: str) -> dict:
    """从自然语言中抽取预算/颜色/品类，构造 search_products 参数。

    设计原因：
        之前把整句当 keyword，导致“130 元以内有蓝白水手服吗”被当成
        一个完整字符串去匹配，结果永远 0 条。这里用确定性正则抽取结构化
        条件，并复用 product_tools 的同义词表，避免两处维护漂移。
    """
    from tools.product_tools import _normalize

    args = {}
    # 预算：取第一个命中的数字
    for pattern in _BUDGET_PATTERNS:
        match = pattern.search(query)
        if match:
            args["price_max"] = int(match.group(1))
            break
    # 颜色：按长度优先找第一个候选，再归一化成单字（蓝/黑/白…）
    for term in _COLOR_TERMS:
        if term in query:
            args["color"] = _normalize(term)
            break
    # 品类：按长度优先找第一个候选，再归一化成标准品类
    for term in _CATEGORY_TERMS:
        if term in query:
            args["product_type"] = _normalize(term)
            break
    return args


def _local_tool_call(emit, call_id: str, tool_name: str, args: dict, context):
    """执行一次本地工具并补发完整轨迹事件。

    所有本地分支都必须经过这里，保证与模型链路共用同一个 executor。
    """
    # 事件 1：工具即将执行
    emit(
        "tool_call",
        {
            "id": call_id,
            "name": tool_name,
            "args_preview": json.dumps(args, ensure_ascii=False)[:120],
        },
    )
    started = time.perf_counter()
    result = tools.execute(tool_name, args, caller="chat", context=context)
    duration_ms = int((time.perf_counter() - started) * 1000)
    error = result.get("error") or {}
    # 结果摘要：成功取数据前 80 字，失败取可读错误
    result_summary = (
        tools.audit.summarize(result.get("data"), limit=80)
        if result.get("ok")
        else str(error.get("message", ""))[:80]
    )
    # 事件 2：工具执行完成，携带阶段明细/幂等/超时类型
    emit(
        "tool_result",
        {
            "id": call_id,
            "name": tool_name,
            "ok": bool(result.get("ok")),
            "code": error.get("code", ""),
            "duration_ms": duration_ms,
            "summary": json.dumps(args, ensure_ascii=False)[:120],
            "result_summary": result_summary,
            "truncated": bool(result.get("truncated")),
            "cache_hit": bool(result.get("cache_hit")),
            "stages": result.get("stages") or [],
            "timeout_kind": result.get("timeout_kind", ""),
        },
    )
    # 事件 3：检索类工具补发命中条目
    retrieval = _retrieval_payload(tool_name, result, duration_ms)
    if retrieval:
        emit("retrieval", retrieval)
    return result


def _local_answer(query: str, emit, context) -> str:
    """无 Key / 模型不可用时的确定性意图路由。

    规则顺序（与课程要求一致）：
        尺码 → 商品编号详情 → 售后/保养 → 商品检索 → 澄清
    每个分支都调用 `tools.execute()`，因此权限、校验、超时、审计、
    幂等与失败回传与模型链路完全一致。
    """
    # ---------- 1. 尺码意图：提取腰围/身高/体重 ----------
    waist_match = _WAIST_RE.search(query)
    height_match = _HEIGHT_RE.search(query)
    weight_match = _WEIGHT_RE.search(query)
    if waist_match or height_match or weight_match:
        size_args = {}
        if waist_match:
            size_args["waist_cm"] = int(waist_match.group(1))
        if height_match:
            size_args["height_cm"] = int(height_match.group(1))
        if weight_match:
            size_args["weight_kg"] = int(weight_match.group(1))
        result = _local_tool_call(emit, "local-size", "check_size", size_args, context)
        data = result.get("data") if result.get("ok") else None
        if isinstance(data, dict):
            top = f"，上衣可参考 {data['top_size']} 码" if data.get("top_size") else ""
            answer = (
                f"按{data.get('basis', '你提供的数据')}推荐裙子 {data['skirt_size']} 码{top}。"
                f"{data.get('note', '')}"
            )
        else:
            hint = (result.get("error") or {}).get("hint", "请检查输入的数值范围")
            answer = f"尺码计算没有成功：{hint}。"
        _emit_text_as_delta(answer, emit)
        return answer

    # ---------- 2. 商品编号详情意图 ----------
    id_match = _PRODUCT_ID_RE.search(query)
    if id_match:
        product_id = id_match.group(0).upper()
        result = _local_tool_call(
            emit, "local-detail", "get_product_detail", {"product_id": product_id}, context
        )
        data = result.get("data") if result.get("ok") else None
        if isinstance(data, dict) and data.get("product"):
            product = data["product"]
            answer = (
                f"{product['product_id']} {product['name']} 售价 ¥{product['price']}，"
                f"面料为{product['material']}，风格是{product['style']}，"
                f"可选尺码：{product['sizes']}。"
            )
        else:
            answer = f"没有查到 {product_id}，可以确认一下编号，或告诉我颜色/类型帮你找。"
        _emit_text_as_delta(answer, emit)
        return answer

    # ---------- 3. 售后 / 保养 / 注意事项意图 ----------
    if _AFTER_SALE_RE.search(query):
        result = _local_tool_call(
            emit, "local-knowledge", "search_knowledge", {"query": query[:120], "top_k": 2}, context
        )
        data = result.get("data") if result.get("ok") else None
        items = data.get("items") if isinstance(data, dict) else []
        if items:
            answer = "根据店铺说明：" + "；".join(
                str(item.get("document", "")) for item in items[:2]
            )
        else:
            answer = "知识库里暂时没有相关说明，可以换个说法再问，或联系店铺客服确认。"
        _emit_text_as_delta(answer, emit)
        return answer

    # ---------- 4. 商品检索意图 ----------
    if _PRODUCT_HINT_RE.search(query):
        # 先抽结构化条件，禁止把整句当 keyword
        filters = _extract_product_filters(query)
        if filters:
            search_args = dict(filters)
            search_args["limit"] = 5
            listed_all = False
        else:
            # 没有任何结构化条件时返回常见款式，并明确说明这是“全部常见款”
            search_args = {"limit": 5}
            listed_all = True
        result = _local_tool_call(
            emit,
            "local-search-products",
            "search_products",
            search_args,
            context,
        )
        data = result.get("data") if result.get("ok") else None
        items = data.get("items") if isinstance(data, dict) else []
        if items:
            names = "、".join(f"{item['product_id']} {item['name']}" for item in items)
            first = items[0]
            prefix = "已列出全部常见款式：" if listed_all else "店里目前有这些比较合适的款式："
            answer = (
                f"{prefix}{names}。"
                f"其中 {first['product_id']} 售价 ¥{first['price']}，"
                f"风格是{first['style']}。"
            )
        else:
            # 零命中如实说明，不退化成“前 3 件”硬推
            answer = "目前没有符合这个条件的商品，可以放宽颜色、类型或预算后再试试。"
        _emit_text_as_delta(answer, emit)
        return answer

    # ---------- 5. 无法判断：追问澄清 ----------
    answer = "我还不太确定你想找什么，可以告诉我颜色、款式（水手服/百褶裙）、预算或身高体重吗？"
    _emit_text_as_delta(answer, emit)
    return answer


# ---------------------------------------------------------------------------
# 统一 Agent 流（SSE 事件生成器）
# ---------------------------------------------------------------------------


def stream_agent(
    query: str,
    history: list[dict[str, str]],
    *,
    use_rag: bool = True,
    force_tool: bool = False,
    holder: dict | None = None,
):
    """生成整个对话过程的 SSE 帧，并把最终答案写入 holder["answer"]。

    事件顺序：step → (retrieval/tool_call/tool_result)* → delta* → done
    任何异常都会收敛成 error 事件，并尽量补一个兜底回答。
    """
    # holder 用于非流式接口取回最终文本
    holder = holder if holder is not None else {}
    # 本次请求的执行上下文：request_id 串联审计，cache 实现请求内幂等
    context = tools.ExecutionContext(caller="chat")
    context.request_id = context.new_request_id()
    used_tools = False
    answer = ""
    started = time.perf_counter()

    try:
        if not API_KEY or client is None:
            # 无 Key：直接走本地兜底，并告知前端原因
            yield _sse("step", {"label": "未配置 API Key，正在使用本地检索兜底…"})
            yield _sse("notice", {"reason": "未配置 DEEPSEEK_API_KEY"})
            answer = yield from _yield_local_answer(query, context)
            used_tools = True
            yield _sse("done", {
                "answer": answer,
                "duration_ms": int((time.perf_counter() - started) * 1000),
                "mode": "demo",
            })
            holder["answer"] = answer
            return

        # 是否启用工具调用：环境变量可一键关闭
        tool_mode = USE_TOOL_CALLING
        messages = _build_messages(query, history, use_rag, tool_mode)

        # 定义一个把事件转成 SSE 帧的发送器，内部直接 yield 由生成器负责
        # 注意：Python 生成器不能在普通回调里 yield，因此用列表累积后统一输出
        pending: list[str] = []
        emit = lambda event, payload: pending.append(_sse(event, payload))

        yield _sse("step", {"label": "正在理解你的需求…"})

        if tool_mode:
            answer_or_none = None
            try:
                answer_or_none, used_tools = _tool_stage(messages, emit, context, force_tool)
            except Exception as exc:
                # 模型不支持 tools → 降级为单轮直答，并提示用户
                if _is_tools_unsupported(exc):
                    yield from _flush(pending)
                    pending.clear()
                    yield _sse("notice", {"reason": "当前模型不支持工具调用，已切换为单轮直答"})
                    legacy = _build_messages(query, history, use_rag, tool_mode=False)
                    yield _sse("step", {"label": "正在生成回答…"})
                    answer = _stream_final(legacy, emit)
                    yield from _flush(pending)
                    pending.clear()
                    used_tools = False
                else:
                    raise
            else:
                # 工具阶段产生的所有事件先发给前端
                yield from _flush(pending)
                pending.clear()
                if answer_or_none is None:
                    # 防御性分支：正常情况下工具阶段一定会返回确定性文案，
                    # 不再发起不带 tools 的模型请求，避免模型输出内部协议标记。
                    answer = "我已查询完店铺数据，但没有拿到可展示的结果，请换个条件再试。"
                    _emit_text_as_delta(answer, emit)
                else:
                    answer = answer_or_none
                    # 没有工具调用时模型一次性返回，切成小片模拟流式
                    _emit_text_as_delta(answer, emit)
                yield from _flush(pending)
                pending.clear()
        else:
            # 旧路径：单轮流式直答（回退开关生效）
            legacy = _build_messages(query, history, use_rag, tool_mode=False)
            yield from _flush(pending)
            pending.clear()
            yield _sse("step", {"label": "正在生成回答…"})
            answer = _stream_final(legacy, emit)
            yield from _flush(pending)
            pending.clear()

        # 最终答案统一去掉 HTML/工具协议标记；流式 delta 已由前端做同样的清洗
        answer = _strip_html(answer)
        if not answer:
            answer = "抱歉，本次查询没有返回可用结果，请换个条件再试。"
        yield _sse("done", {
            "answer": answer,
            "duration_ms": int((time.perf_counter() - started) * 1000),
            "mode": "tool" if used_tools else "direct",
        })
        holder["answer"] = answer

    except Exception as exc:
        # 模型异常：给前端可读原因，并尝试本地兜底，避免整页无回复
        yield _sse("error", {"message": _friendly_model_error(exc)})
        try:
            yield _sse("notice", {"reason": _friendly_model_error(exc)})
            answer = yield from _yield_local_answer(query, context)
            answer = _strip_html(answer)
            holder["answer"] = answer
        except Exception:
            # 兜底也失败时至少返回一句可读文案
            answer = "抱歉，服务暂时不可用，请稍后重试。"
            yield _sse("delta", {"delta": answer})
            holder["answer"] = answer
        yield _sse("done", {
            "answer": answer,
            "duration_ms": int((time.perf_counter() - started) * 1000),
            "mode": "demo",
        })
def _flush(frames: list[str]):
    """把累积的 SSE 帧逐个 yield 出去。"""
    for frame in frames:
        yield frame


def _yield_local_answer(query: str, context):
    """本地兜底回答的生成器包装：先发工具事件，再发 delta。"""
    # 工具事件与文本通过同一个 pending 列表收集后统一输出
    pending: list[str] = []
    emit = lambda event, payload: pending.append(_sse(event, payload))
    answer = _local_answer(query, emit, context)
    yield from _flush(pending)
    return answer


def extract_query():
    """从请求中取出问题、会话 ID、历史与开关参数。

    兼容 JSON 与表单；字段名支持 query/message/question。
    """
    data = request.get_json(silent=True) or request.form or {}
    query = (
        data.get("query")
        or data.get("message")
        or data.get("question")
        or ""
    ).strip()
    session_id = str(data.get("session_id") or "default")
    history = data.get("history")
    if not isinstance(history, list):
        history = None
    use_rag = data.get("use_rag", True)
    use_history = data.get("use_history", True)
    # force_tool 仅供演示/测试，布尔严格判断
    force_tool = data.get("force_tool", False)
    return (
        query,
        session_id,
        history,
        bool(use_rag),
        bool(use_history),
        bool(force_tool),
    )


# ---------------------------------------------------------------------------
# 接口
# ---------------------------------------------------------------------------


@app.post("/api/chat")
def chat():
    """非流式聊天接口：内部复用同一套 Agent 流，最后返回完整答案。"""
    query, session_id, history, use_rag, use_history, force_tool = extract_query()
    if not query:
        return jsonify({"error": "缺少 query 字段，请传入要提问的内容"}), 400

    # 前端未传历史时使用服务端会话历史
    if history is None:
        history = SESSIONS.get(session_id)
    history = _sanitize_history(history if use_history else [])

    holder = {}
    # 消费生成器以完成整个工具循环，答案从 holder 取
    for _ in stream_agent(query, history, use_rag=use_rag, force_tool=force_tool, holder=holder):
        pass

    answer = holder.get("answer", "")
    # 更新会话历史，只保留最近 20 条；超过一个月的旧历史归档到 history_achieve.txt
    new_history = list(history)
    new_history.append({"role": "user", "content": query, "timestamp": time.time()})
    new_history.append({"role": "assistant", "content": answer, "timestamp": time.time()})
    combined_history = _achive_and_extract_old_history(new_history)
    SESSIONS[session_id] = combined_history[-20:]

    return jsonify({"answer": answer, "session_id": session_id})


@app.post("/api/chat/stream")
def chat_stream():
    """SSE 流式接口：工具轨迹 + 最终答案分片。"""
    query, session_id, history, use_rag, use_history, force_tool = extract_query()
    if not query:
        return jsonify({"error": "缺少 query 字段，请传入要提问的内容"}), 400

    if history is None:
        history = SESSIONS.get(session_id)
    history = _sanitize_history(history if use_history else [])

    holder = {}

    @stream_with_context
    def generate():
        """逐帧转发 Agent SSE 事件流，并在流结束后回写服务端会话历史。"""
        for frame in stream_agent(
            query, history, use_rag=use_rag, force_tool=force_tool, holder=holder
        ):
            yield frame
        # 流结束后更新服务端会话历史；超过一个月的旧历史归档到 history_achieve.txt
        answer = holder.get("answer", "")
        new_history = list(history)
        new_history.append({"role": "user", "content": query, "timestamp": time.time()})
        new_history.append({"role": "assistant", "content": answer, "timestamp": time.time()})
        combined_history = _achive_and_extract_old_history(new_history)
        SESSIONS[session_id] = combined_history[-20:]

    response = Response(generate(), mimetype="text/event-stream")
    # SSE 禁止缓存与代理缓冲
    response.headers["Cache-Control"] = "no-cache"
    response.headers["X-Accel-Buffering"] = "no"
    return _apply_cors_headers(response)


@app.get("/api/health")
def health():
    """健康检查：同时暴露工具数量，便于冒烟验证。"""
    return jsonify({"status": "ok", "tools": len(tools.REGISTRY)})


if __name__ == "__main__":
    # 仅本项目：若当前 Python 的 sqlite 过低，自动切换到 .venv / Python 3.12 后重启本脚本。
    # 该调用放在 __main__ 分支，不影响 `import app`（测试/部署）行为。
    from runtime import maybe_reexec

    maybe_reexec(os.path.abspath(__file__))

    # 启动时后台预热向量模型，避免首个知识检索请求超时
    try:
        from tools.knowledge_tools import warmup

        threading.Thread(target=warmup, daemon=True).start()
    except Exception:
        pass
    app.run(host="127.0.0.1", port=5000, debug=False)
