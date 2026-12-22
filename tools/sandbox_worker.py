"""沙箱工作进程：从 stdin 读取 JSON 行并执行工具 handler。

协议：
    启动时先输出 {"status": "ready"}
    请求：{"id": "...", "tool": "search_products", "args": {...}}
    响应：{"id": "...", "status": "ok", "data": ...}
          {"id": "...", "status": "error", "code": "E_...", "message": "...", "hint": "..."}

说明：
    - 参数校验由父进程 executor 完成，本进程只负责执行；
    - stdout 只允许输出 JSON 行，任何调试信息必须走 stderr（本实现不打印）；
    - 进程通过 `python -m tools.sandbox_worker` 启动，cwd 为项目根目录。
"""

from __future__ import annotations

import json
import sys

import tools


def _send(payload: dict) -> None:
    """输出一行 JSON 并立即刷新，保证父进程能及时读到。"""
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def main() -> None:
    """就绪握手后进入请求循环。"""
    # 握手：父进程收到 ready 后才开始发请求
    _send({"status": "ready"})

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except Exception:
            # 无法解析时返回带空 id 的错误，父进程会因 id 不匹配而忽略
            _send({"id": "", "status": "error", "code": "E_INVALID_ARGS", "message": "请求不是合法 JSON"})
            continue

        request_id = request.get("id", "")
        tool_name = request.get("tool", "")
        args = request.get("args") or {}

        spec = tools.get(tool_name)
        if spec is None:
            _send(
                {
                    "id": request_id,
                    "status": "error",
                    "code": "E_UNKNOWN_TOOL",
                    "message": f"工具 {tool_name} 不存在",
                    "hint": "请使用已注册的只读工具",
                }
            )
            continue

        try:
            # 执行体异常在本进程内收敛，父进程只看到结构化错误
            data = spec.handler(args)
            _send({"id": request_id, "status": "ok", "data": data})
        except tools.ToolError as exc:
            _send(
                {
                    "id": request_id,
                    "status": "error",
                    "code": exc.code.value,
                    "message": exc.message,
                    "hint": exc.hint,
                }
            )
        except Exception as exc:
            # 不把堆栈写进响应，只记录异常类型与消息
            _send(
                {
                    "id": request_id,
                    "status": "error",
                    "code": "E_INTERNAL",
                    "message": f"工具 {tool_name} 执行失败",
                    "hint": "请稍后重试",
                    "detail": f"{type(exc).__name__}: {exc}",
                }
            )


if __name__ == "__main__":
    main()
