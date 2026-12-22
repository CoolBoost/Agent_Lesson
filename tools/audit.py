"""JSONL 审计日志。

设计原因：
    幻灯片要求“可追溯”。每一次工具调用（无论成功、失败还是被拒绝）
    都落一行 JSON，答辩论据（越权/注入被拦）时可直接查看日志。
    使用 JSONL 而非数据库：零依赖、易追加、可被 grep/脚本直接分析。
"""

from __future__ import annotations

import json
import os
import threading
import time

# 日志文件固定放在项目根目录的 logs/tool_audit.jsonl
_BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_LOG_DIR = os.path.join(_BASE_DIR, "logs")
_LOG_PATH = os.path.join(_LOG_DIR, "tool_audit.jsonl")

# 多线程执行工具时串行写文件，避免 JSON 行互相穿插
_LOCK = threading.Lock()


def _ensure_dir() -> None:
    """确保日志目录存在；已存在时 exist_ok 不会报错。"""
    os.makedirs(_LOG_DIR, exist_ok=True)


def summarize(value, limit: int = 200) -> str:
    """把任意参数压成一行摘要，用于审计与前端展示。

    截断到 limit 字符，避免超长参数把日志撑大。
    """
    try:
        # ensure_ascii=False 保留中文，便于人工阅读
        text = json.dumps(value, ensure_ascii=False, default=str)
    except Exception:
        # 极端情况下（循环引用等）退化为字符串表示
        text = str(value)
    # 换行与回车替换为空格，保证一条日志始终是一行
    text = text.replace("\n", " ").replace("\r", " ")
    if len(text) > limit:
        return text[:limit] + "…"
    return text


def log(
    *,
    caller: str,
    tool: str,
    args_summary: str,
    ok: bool,
    status: str,
    duration_ms: int,
    reason: str = "",
    request_id: str = "",
    cache_hit: bool = False,
    result_summary: str = "",
    timeout_kind: str = "",
) -> None:
    """追加一条审计记录。

    参数均为关键字形式，避免调用处顺序写错。
    写入失败不影响主流程（工具调用不能因为日志盘满就崩）。
    """
    record = {
        # 毫秒时间戳 + 可读时间，便于排序与肉眼查看
        "ts": round(time.time(), 3),
        "time": time.strftime("%Y-%m-%d %H:%M:%S"),
        "request_id": request_id,
        "caller": caller,
        "tool": tool,
        "args": args_summary,
        "ok": bool(ok),
        "status": status,
        "duration_ms": int(duration_ms),
        "reason": reason,
        # 以下字段用于可观测性：幂等命中、结果摘要、超时类型
        "cache_hit": bool(cache_hit),
        "result_summary": result_summary,
        "timeout_kind": timeout_kind,
    }
    try:
        _ensure_dir()
        line = json.dumps(record, ensure_ascii=False)
        # 加锁保证并发写入的每一行完整
        with _LOCK:
            with open(_LOG_PATH, "a", encoding="utf-8") as handle:
                handle.write(line + "\n")
    except Exception:
        # 审计是旁路能力，失败时静默，绝不阻断业务
        pass
