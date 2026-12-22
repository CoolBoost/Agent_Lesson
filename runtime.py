"""项目专用运行时选择器。

目标：
    只让本项目使用“适配 Chroma 的 Python 3.12 环境”，不修改系统默认
    Python，也不要求用户每次手动输入 `py -3.12`。

选择顺序：
    1. 项目内 `.venv`（若存在，优先；它复用 3.12 已安装依赖）
    2. 环境变量 `JK_PYTHON` 指定的解释器
    3. 当前解释器（若 sqlite >= 3.35 且能导入 chromadb）
    4. `py -3.12 / -3.13 / -3.11 / -3.10` 注册的解释器
    5. PATH 中的 `python3.12` 等命令

判定标准：
    - sqlite3 >= 3.35.0（ChromaDB 硬性要求）
    - 能 `import chromadb`（真正具备向量检索能力）

本模块保持 Python 3.9 兼容，以便旧解释器也能执行选择逻辑。
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys

# 项目根目录：所有候选路径都相对它计算
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# ChromaDB 要求的最低 SQLite 版本
MIN_SQLITE = (3, 35, 0)

# 探测脚本：一次输出 sqlite 版本与 chromadb 是否可导入
_PROBE_CODE = (
    "import sqlite3\n"
    "print('.'.join(str(x) for x in sqlite3.sqlite_version_info))\n"
    "try:\n"
    "    import chromadb\n"
    "    print('chromadb-ok')\n"
    "except Exception:\n"
    "    print('chromadb-missing')\n"
)


def _parse_version(text: str) -> tuple:
    """把 "3.49.1" 解析成 (3, 49, 1)，解析失败返回 (0, 0, 0)。"""
    parts = []
    for piece in str(text).strip().split("."):
        try:
            parts.append(int(piece))
        except ValueError:
            parts.append(0)
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts[:3])


def probe_python(exe_path: str) -> dict:
    """探测指定解释器的 sqlite 与 chromadb 能力。

    返回 {ok, sqlite, chromadb, error}；任何启动失败都视为不可用。
    """
    result = {"ok": False, "sqlite": "0.0.0", "chromadb": False, "error": ""}
    if not exe_path or not os.path.exists(exe_path):
        result["error"] = "解释器不存在"
        return result
    try:
        completed = subprocess.run(
            [exe_path, "-c", _PROBE_CODE],
            capture_output=True,
            text=True,
            timeout=20,
        )
    except Exception as exc:
        result["error"] = f"{type(exc).__name__}: {exc}"
        return result
    if completed.returncode != 0:
        # 失败时只保留最后一行，避免把整段堆栈打印到启动日志
        tail = (completed.stderr or "").strip().splitlines()
        result["error"] = tail[-1] if tail else "探测失败"
        return result
    lines = [line.strip() for line in (completed.stdout or "").splitlines() if line.strip()]
    if lines:
        result["sqlite"] = lines[0]
    result["chromadb"] = "chromadb-ok" in lines
    result["ok"] = _parse_version(result["sqlite"]) >= MIN_SQLITE and result["chromadb"]
    return result


def _venv_python() -> str:
    """返回项目内 .venv 的解释器路径（不存在时返回空串）。"""
    if os.name == "nt":
        path = os.path.join(BASE_DIR, ".venv", "Scripts", "python.exe")
    else:
        path = os.path.join(BASE_DIR, ".venv", "bin", "python")
    return path if os.path.exists(path) else ""


def _py_launcher_path(version: str) -> str:
    """通过 Windows py 启动器解析指定版本的真实解释器路径。"""
    try:
        completed = subprocess.run(
            ["py", f"-{version}", "-c", "import sys;print(sys.executable)"],
            capture_output=True,
            text=True,
            timeout=15,
        )
    except Exception:
        return ""
    if completed.returncode != 0:
        return ""
    path = (completed.stdout or "").strip().splitlines()
    return path[-1] if path else ""


def candidates() -> list:
    """按优先级返回候选解释器路径（已去重，保持顺序）。"""
    found = []
    seen = set()

    def add(path: str) -> None:
        """按平台大小写规则去重后追加候选 Python 路径。"""
        # Windows 路径大小写不敏感，统一小写去重
        key = os.path.normcase(path or "")
        if path and key not in seen:
            seen.add(key)
            found.append(path)

    # 1. 项目内虚拟环境
    add(_venv_python())
    # 2. 显式指定的解释器
    add(os.environ.get("JK_PYTHON", ""))
    # 3. 当前解释器
    add(sys.executable)
    # 4. py 启动器注册的版本（3.12 优先）
    if os.name == "nt":
        for version in ("3.12", "3.13", "3.11", "3.10"):
            add(_py_launcher_path(version))
    # 5. PATH 中的版本化命令
    for name in ("python3.12", "python3.13", "python3.11", "python3.10"):
        add(shutil.which(name) or "")
    return found


def find_preferred_python() -> str:
    """返回第一个同时满足 sqlite>=3.35 且可导入 chromadb 的解释器。

    找不到时返回空串，由调用方回退到当前解释器（功能降级但可运行）。
    """
    for path in candidates():
        if probe_python(path)["ok"]:
            return path
    return ""


def current_is_ready() -> bool:
    """当前解释器是否已满足 Chroma 运行条件。"""
    # 快速通道：先看 sqlite 版本，避免每次都付出 import chromadb 的代价
    try:
        import sqlite3

        if tuple(sqlite3.sqlite_version_info[:3]) < MIN_SQLITE:
            return False
    except Exception:
        return False
    return probe_python(sys.executable)["ok"]


def describe(exe_path: str) -> str:
    """生成一行环境说明，供启动日志打印。"""
    info = probe_python(exe_path)
    if info["ok"]:
        return (
            f"运行时：{exe_path}（Python sqlite {info['sqlite']}，ChromaDB 可用）"
        )
    return (
        f"运行时：{exe_path}（sqlite {info['sqlite']}，ChromaDB 不可用，将降级为本地检索）"
    )


def maybe_reexec(script_path: str) -> None:
    """若当前解释器不适配 Chroma，则用优选解释器重新执行本脚本。

    仅应在 `if __name__ == "__main__"` 分支调用，避免影响被导入与测试。
    通过环境变量防止无限重入。
    """
    # 已经重入过就不再尝试，保证一定能退出选择流程
    if os.environ.get("JK_RUNTIME_REEXEC") == "1":
        return
    if current_is_ready():
        return
    preferred = find_preferred_python()
    if not preferred:
        return
    # 同一个解释器没有必要重启
    if os.path.normcase(preferred) == os.path.normcase(sys.executable):
        return
    print(f"[runtime] 当前解释器不适配 Chroma，切换为：{preferred}")
    os.environ["JK_RUNTIME_REEXEC"] = "1"
    # os.execv 直接替换当前进程，Ctrl+C 与退出码行为与直接启动一致
    os.execv(preferred, [preferred, script_path] + sys.argv[1:])


if __name__ == "__main__":
    # 手动自检：打印候选与最终选择
    for item in candidates():
        info = probe_python(item)
        print(item, info)
    print("preferred =", find_preferred_python() or "(none)")
