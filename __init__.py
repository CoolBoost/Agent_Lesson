"""一键启动脚本：同时拉起 Flask 后端（5000）与静态前端（5001）。

关键行为：
    - 由 runtime.py 自动优选 `.venv` 或 Python 3.12+，不改系统默认解释器；
    - 启动前检查端口占用，给出可读提示；
    - 后端启动后用 /api/health 轮询确认就绪（最多 20 秒），就绪后才开浏览器；
    - Ctrl+C 时 terminate() 并 wait() 两个子进程，避免留下孤儿进程。

用法：
    python __init__.py
    $env:JK_PYTHON="C:\\path\\to\\python.exe"   # 强制指定解释器
    $env:JK_NO_BROWSER="1"                      # 不自动打开浏览器
"""

import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser

from runtime import describe, find_preferred_python
from backend_config import key_status_label

# 项目根目录：无论从哪个工作目录执行本脚本都能定位到 app.py / webui.py
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

BACKEND_PORT = 5000
FRONTEND_PORT = 5001
HEALTH_URL = f"http://127.0.0.1:{BACKEND_PORT}/api/health"


def _start(script_name: str, python_exe: str, extra_env=None) -> subprocess.Popen:
    """以选定解释器启动一个子进程。

    - 统一使用项目优选解释器，保证后端具备 Chroma 能力；
    - `-u` 强制无缓冲输出，日志实时可见；
    - `cwd=BASE_DIR` 保证 config.yaml、shop.db 等相对路径可用；
    - extra_env 用于给前端注入 JK_NO_BROWSER=1，避免双开浏览器。
    """
    script_path = os.path.join(BASE_DIR, script_name)
    env = os.environ.copy()
    if extra_env:
        env.update(extra_env)
    return subprocess.Popen(
        [python_exe, "-u", script_path],
        cwd=BASE_DIR,
        env=env,
    )


def _port_in_use(port: int) -> bool:
    """检测端口是否已被监听（0.2 秒超时，避免误判）。"""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.2)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def _wait_health(timeout_s: float = 20.0) -> tuple:
    """轮询 /api/health，返回 (是否就绪, 最后一次错误)。"""
    deadline = time.time() + timeout_s
    last_error = ""
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(HEALTH_URL, timeout=1.5) as response:
                if response.status == 200:
                    return True, ""
                last_error = f"HTTP {response.status}"
        except (urllib.error.URLError, ConnectionError, TimeoutError) as exc:
            last_error = f"{type(exc).__name__}: {exc}"
        time.sleep(0.4)
    return False, last_error


def _stop(processes) -> None:
    """先 terminate 再 wait，确保子进程被回收。"""
    for process in processes:
        if process is None or process.poll() is not None:
            continue
        try:
            process.terminate()
        except Exception:
            pass
    for process in processes:
        if process is None:
            continue
        try:
            process.wait(timeout=5)
        except Exception:
            try:
                process.kill()
            except Exception:
                pass


def main() -> int:
    """启动前后端并阻塞，直到 Ctrl+C 或任一子进程退出。"""
    # 选择适配 Chroma 的解释器；找不到时回退当前解释器（功能降级但可运行）
    python_exe = find_preferred_python() or sys.executable
    print(describe(python_exe))
    print("后端模型凭据：" + key_status_label())

    # 端口占用检查：提前失败比启动后 500 更易排查
    for port, label in ((BACKEND_PORT, "后端"), (FRONTEND_PORT, "前端")):
        if _port_in_use(port):
            print(f"[错误] {label}端口 {port} 已被占用，无法启动。")
            print(f"        排查：netstat -ano | findstr :{port}")
            print("        处理：结束占用进程，或先停止已在运行的本项目服务。")
            return 1

    # 先起后端，等健康检查通过后再起前端/开浏览器
    backend = _start("app.py", python_exe)
    print(f"后端进程已启动 (pid={backend.pid})，等待 {HEALTH_URL} 就绪...")
    ready, error = _wait_health()
    if not ready:
        print(f"[错误] 后端在 20 秒内未就绪：{error}")
        print("        常见原因：依赖未安装、shop.db 缺失、5000 端口被抢占。")
        print("        排查：直接运行 python app.py 查看完整报错。")
        _stop([backend])
        return 1

    # 前端子进程禁止自行开浏览器，由本脚本统一在健康检查通过后打开一次
    frontend = _start("webui.py", python_exe, {"JK_NO_BROWSER": "1"})
    print(f"前端进程已启动 (pid={frontend.pid})：http://127.0.0.1:{FRONTEND_PORT}")
    print("后端健康检查通过。按 Ctrl+C 同时结束后端与前端。")

    # 允许测试时禁止自动打开浏览器
    if os.environ.get("JK_NO_BROWSER") != "1":
        threading_open = __import__("threading").Timer(
            1.0, lambda: webbrowser.open(f"http://127.0.0.1:{FRONTEND_PORT}")
        )
        threading_open.daemon = True
        threading_open.start()

    try:
        # 任一子进程退出即结束等待，并把退出码反馈给用户
        while True:
            if backend.poll() is not None:
                print(f"后端已退出（exit={backend.returncode}），正在停止前端...")
                break
            if frontend.poll() is not None:
                print(f"前端已退出（exit={frontend.returncode}），正在停止后端...")
                break
            time.sleep(0.5)
    except KeyboardInterrupt:
        print("\n收到 Ctrl+C，正在结束后端与前端...")
    finally:
        _stop([backend, frontend])
    return 0


if __name__ == "__main__":
    sys.exit(main())
