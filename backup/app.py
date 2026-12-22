"""
樱町制服馆智能购物助手 - Flask 后端服务

把原 __init__.py 里 input() 接收终端输入的逻辑，改为接收前端 POST 请求的接口。

启动：
    python app.py

接口：
    POST /api/chat
    Content-Type: application/json
    Body: {"query": "我想买一条JK制服裙子"}
    Response: {"answer": "...", "session_id": "..."}

    POST /api/chat/stream
    同上，但以 SSE 流式返回（可选）。
"""

from __future__ import annotations

import json
import os

from flask import Flask, Response, jsonify, request, stream_with_context

from openai import (
    APIConnectionError,
    APIStatusError,
    AuthenticationError,
    OpenAI,
    RateLimitError,
)
from backup.product import search_headers, search_all_shops
from backup.rag_memory_test import search_vector_database

app = Flask(__name__, static_folder="frontend", static_url_path="")

# ---------------------------------------------------------------------------
# 跨域（CORS）：前端由 webui.py 在 5001 端口提供，后端在 5000 端口，
# 因此需要显式返回 CORS 响应头，并处理浏览器的 OPTIONS 预检请求。
# ---------------------------------------------------------------------------

CORS_ALLOW_ORIGINS = {
    "http://127.0.0.1:5001",
    "http://localhost:5001",
}


CORS_ALLOW_METHODS = "GET, POST, OPTIONS"
CORS_ALLOW_HEADERS = "Content-Type, Authorization"
CORS_MAX_AGE = "86400"


def _apply_cors_headers(response):
    """给任意响应对象补上跨域头（普通 JSON 与 SSE 流式响应共用）。"""
    origin = request.headers.get("Origin", "")
    # 白名单来源回显；其余来源也回显（本地开发场景），无 Origin 时用 *
    response.headers["Access-Control-Allow-Origin"] = origin if origin else "*"
    response.headers["Vary"] = "Origin"
    response.headers["Access-Control-Allow-Methods"] = CORS_ALLOW_METHODS
    response.headers["Access-Control-Allow-Headers"] = CORS_ALLOW_HEADERS
    response.headers["Access-Control-Max-Age"] = CORS_MAX_AGE
    return response


@app.after_request
def add_cors_headers(response):
    return _apply_cors_headers(response)


@app.route("/api/<path:_path>", methods=["OPTIONS"])
def cors_preflight(_path):
    """统一处理 /api/*（含 /api/chat/stream）的 OPTIONS 预检请求。"""
    return ("", 204)


# ---------------------------------------------------------------------------
# 初始化：读取配置、商品库，创建 DeepSeek 客户端（启动时只执行一次）
# ---------------------------------------------------------------------------

with open("./config.yaml", encoding="utf-8") as f:
    CONFIG = f.read()

with open("./introduction.md", encoding="utf-8") as f:
    INTRODUCTION = f.read()

SQLITE_HEADERS = search_headers()
SQLITE_DATAS = search_all_shops()

client = OpenAI(
    api_key="sk-76252f91d0ab4c7484ed071b0ea582a6",
    base_url="https://api.deepseek.com",
)

# 简单的进程内会话历史（生产环境建议换成数据库/Redis）
SESSIONS: dict[str, list[dict[str, str]]] = {}


def build_messages(query: str, history: list[dict[str, str]] | None = None) -> list[dict[str, str]]:
    """构造发送给 DeepSeek 的消息列表，等价于原脚本中的 messages。"""
    messages: list[dict[str, str]] = [
        {"role": "system", "content": f"[Config]{CONFIG}"},
        {"role": "system", "content": f"以下给出SQLite信息，SQLite的表头字段为：{SQLITE_HEADERS}"},
        {"role": "system", "content": f"[SQLite]{SQLITE_DATAS}"},
        {"role": "system", "content": f"[Introduction]{INTRODUCTION}"},
        {"role": "system",
            "content": f"[Vector_Database]{search_vector_database(query)}"},
    ]
    if history:
        messages.extend(history)
    messages.append({"role": "user", "content": query})
    return messages


def ask_deepseek(query: str, history: list[dict[str, str]] | None = None) -> str:
    """调用 DeepSeek 并一次性返回完整回答。"""
    response = client.chat.completions.create(
        model="deepseek-chat",
        messages=build_messages(query, history),
        temperature=0.7,
        stream=False,
        reasoning_effort="none",
    )
    return response.choices[0].message.content or ""


def ask_deepseek_stream(query: str, history: list[dict[str, str]] | None = None):
    """调用 DeepSeek 逐块产出回答文本。"""
    response = client.chat.completions.create(
        model="deepseek-chat",
        messages=build_messages(query, history),
        temperature=0.7,
        stream=True,
        reasoning_effort="none",
    )
    for chunk in response:
        delta = chunk.choices[0].delta.content
        if delta:
            yield delta


def extract_query() -> tuple[str, str, list[dict[str, str]] | None]:
    """从请求中取出前端发来的问题、会话 ID 与历史记录。

    同时兼容 JSON 与表单提交，字段名支持 query / message / question。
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
    return query, session_id, history


# ---------------------------------------------------------------------------
# 接口
# ---------------------------------------------------------------------------

@app.post("/api/chat")
def chat():
    query, session_id, history = extract_query()
    if not query:
        return jsonify({"error": "缺少 query 字段，请传入要提问的内容"}), 400

    # 若前端没有显式传 history，则使用服务端保存的会话历史
    if history is None:
        history = SESSIONS.get(session_id)

    try:
        answer = ask_deepseek(query, history)
    except Exception as exc:  # 网络或模型异常时返回明确错误
        return jsonify({"error": f"模型调用失败: {exc}"}), 502

    # 更新会话历史（只保留最近若干轮，避免上下文过长）
    new_history = list(history or [])
    new_history.append({"role": "user", "content": query})
    new_history.append({"role": "assistant", "content": answer})
    SESSIONS[session_id] = new_history[-20:]

    return jsonify({"answer": answer, "session_id": session_id})


@app.post("/api/chat/stream")
def chat_stream():
    """SSE 流式接口，适合前端边生成边显示。"""
    query, session_id, history = extract_query()
    if not query:
        return jsonify({"error": "缺少 query 字段，请传入要提问的内容"}), 400

    @stream_with_context
    def generate():
        collected: list[str] = []
        try:
            for delta in ask_deepseek_stream(query, history):
                collected.append(delta)
                payload = json.dumps({"delta": delta}, ensure_ascii=False)
                yield f"event: delta\ndata: {payload}\n\n"
        except Exception as exc:
            payload = json.dumps({"error": str(exc)}, ensure_ascii=False)
            yield f"event: error\ndata: {payload}\n\n"

        answer = "".join(collected)
        new_history = list(history or [])
        new_history.append({"role": "user", "content": query})
        new_history.append({"role": "assistant", "content": answer})
        SESSIONS[session_id] = new_history[-20:]

        yield f"event: done\ndata: {json.dumps({'answer': answer}, ensure_ascii=False)}\n\n"

    response = Response(generate(), mimetype="text/event-stream")
    # SSE 需要显式禁止缓存/缓冲，并单独带上跨域头（流式响应不经过统一 JSON 处理）
    response.headers["Cache-Control"] = "no-cache"
    response.headers["X-Accel-Buffering"] = "no"
    return _apply_cors_headers(response)


@app.get("/api/health")
def health():
    return jsonify({"status": "ok"})


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=True)
