"""常驻工具沙箱：单例子进程 + JSON 行协议。

设计要点：
    - 常驻：避免每次调用都启动解释器（启动成本高）；
    - 就绪握手：父进程确认 worker 已加载完 tools 再发请求；
    - 请求-响应加锁：同一时刻只有一个在途请求，响应与请求一一对应；
    - 超时真终止：超时后 terminate/kill，并标记失效，下次调用懒重启；
    - 并发上限：Semaphore(2)，超过则立即返回 E_LIMIT_EXCEEDED；
    - 环境隔离：只透传必要环境变量，绝不把 DEEPSEEK_API_KEY 传给子进程。
"""

from __future__ import annotations

import atexit
import json
import os
import queue
import subprocess
import sys
import threading
import time
import uuid

# 项目根目录：worker 以它为 cwd 启动，保证能 `import tools`
_BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 允许透传给子进程的环境变量（白名单，避免密钥泄露）
_ENV_ALLOW = {
    "PATH",
    "SYSTEMROOT",
    "SYSTEMDRIVE",
    "WINDIR",
    "TEMP",
    "TMP",
    "PYTHONIOENCODING",
    "PYTHONUTF8",
    # 测试钩子开关：仅 run_all.py 会设置，正常启动不设置
    "JK_ENABLE_TEST_TOOLS",
    "NUMBER_OF_PROCESSORS",
    "PROCESSOR_ARCHITECTURE",
}


class Sandbox:
    """单个常驻 worker 的管理器。"""

    def __init__(self, max_concurrency: int = 2) -> None:
        """初始化沙箱管理器，配置进程锁、串行 I/O 锁与并发信号量。"""
        # 串行化“启动/杀死”动作
        self._start_lock = threading.Lock()
        # 串行化请求-响应，保证响应不会串包
        self._io_lock = threading.Lock()
        # 并发上限：超限立即拒绝，保护主服务
        self._semaphore = threading.Semaphore(max_concurrency)
        # 当前 worker 与响应队列
        self._proc = None
        self._queue = queue.Queue()
        self._reader = None
        # 是否完成就绪握手
        self._ready = False

    # ------------------------------------------------------------------
    # 进程生命周期
    # ------------------------------------------------------------------

    def _safe_env(self) -> dict:
        """构造子进程环境：只保留白名单变量。"""
        env = {
            key: value
            for key, value in os.environ.items()
            if key.upper() in _ENV_ALLOW
        }
        # 统一 UTF-8，避免 Windows 控制台编码导致 JSON 行乱码
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUTF8"] = "1"
        return env

    def _reader_loop(self, proc, response_queue: queue.Queue) -> None:
        """独立读线程：把 stdout 的每一行解析后放入队列。"""
        try:
            for line in proc.stdout:
                line = line.strip()
                if not line:
                    continue
                try:
                    response_queue.put(json.loads(line))
                except Exception:
                    # 非 JSON 行直接忽略，避免污染协议
                    continue
        finally:
            # 进程退出时通知等待方，避免 queue.get 一直阻塞到超时
            response_queue.put({"__eof__": True})

    def _start(self) -> bool:
        """启动 worker 并完成就绪握手；失败返回 False。"""
        with self._start_lock:
            # 已有存活进程则直接复用
            if self._proc is not None and self._proc.poll() is None and self._ready:
                return True
            self._kill_locked()
            try:
                # -u 保证子进程输出不缓冲；cwd 为项目根，支持 -m tools.sandbox_worker
                proc = subprocess.Popen(
                    [sys.executable, "-u", "-m", "tools.sandbox_worker"],
                    cwd=_BASE_DIR,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    bufsize=1,
                    env=self._safe_env(),
                )
            except Exception:
                return False

            response_queue = queue.Queue()
            reader = threading.Thread(
                target=self._reader_loop,
                args=(proc, response_queue),
                daemon=True,
            )
            reader.start()
            self._proc = proc
            self._queue = response_queue
            self._reader = reader

            # 就绪握手：最多等 15 秒（首次导入 tools 可能需要一点时间）
            try:
                first = response_queue.get(timeout=15)
            except queue.Empty:
                self._kill_locked()
                return False
            if first.get("status") != "ready":
                self._kill_locked()
                return False
            self._ready = True
            return True

    def _kill_locked(self) -> None:
        """终止 worker（调用方需持有 _start_lock 或 _io_lock）。"""
        proc = self._proc
        self._proc = None
        self._ready = False
        # 换新队列，隔离旧读线程可能残留的消息
        self._queue = queue.Queue()
        if proc is None:
            return
        if proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=1.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

    def reset(self) -> None:
        """测试/维护用：强制停止当前 worker。"""
        with self._start_lock:
            self._kill_locked()

    def worker_alive(self) -> bool:
        """当前 worker 是否存活且已完成握手。"""
        return self._proc is not None and self._proc.poll() is None and self._ready

    # ------------------------------------------------------------------
    # 调用
    # ------------------------------------------------------------------

    def call(self, tool_name: str, args: dict, timeout_s: float) -> dict:
        """在沙箱中执行一次工具。

        返回：
            {"status": "ok", "data": ...}
            {"status": "error", "code": "...", "message": "...", "hint": "..."}
            {"status": "timeout"}
            {"status": "limited"}
        """
        # 并发上限：拿不到许可立即拒绝，避免请求堆积拖垮主服务
        if not self._semaphore.acquire(timeout=0.05):
            return {
                "status": "limited",
                "code": "E_LIMIT_EXCEEDED",
                "message": "工具并发已达上限，请稍后重试",
            }
        try:
            # 请求-响应串行化
            with self._io_lock:
                if not self._start():
                    return {
                        "status": "error",
                        "code": "E_INTERNAL",
                        "message": "工具沙箱启动失败",
                        "hint": "请检查 Python 环境是否可导入 tools",
                    }

                request_id = uuid.uuid4().hex
                payload = json.dumps(
                    {"id": request_id, "tool": tool_name, "args": args},
                    ensure_ascii=False,
                )
                try:
                    self._proc.stdin.write(payload + "\n")
                    self._proc.stdin.flush()
                except Exception:
                    self._kill_locked()
                    return {
                        "status": "error",
                        "code": "E_INTERNAL",
                        "message": "工具沙箱通信失败",
                        "hint": "请稍后重试",
                    }

                deadline = time.time() + max(0.1, float(timeout_s))
                while True:
                    remaining = deadline - time.time()
                    if remaining <= 0:
                        # 超时：真终止，而不是让慢执行体继续占用资源
                        self._kill_locked()
                        return {"status": "timeout"}
                    try:
                        message = self._queue.get(timeout=remaining)
                    except queue.Empty:
                        self._kill_locked()
                        return {"status": "timeout"}

                    # worker 退出：清理并返回可读错误
                    if message.get("__eof__"):
                        self._kill_locked()
                        return {
                            "status": "error",
                            "code": "E_INTERNAL",
                            "message": "工具沙箱进程已退出",
                            "hint": "请稍后重试",
                        }
                    # 只接受本次请求的响应，忽略历史残留
                    if message.get("id") == request_id:
                        return message
        finally:
            # 无论成功、失败还是超时都要释放并发许可
            self._semaphore.release()


# 进程级单例：不预启动，首次调用时懒加载
SANDBOX = Sandbox()

# 进程退出时清理子进程，避免留下孤儿进程
atexit.register(SANDBOX.reset)
