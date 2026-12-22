"""后端专用的本机模型凭据配置。

只读取两种来源：
    1. 当前进程环境变量 DEEPSEEK_API_KEY；
    2. Windows 当前用户的持久环境变量 DEEPSEEK_API_KEY。

凭据不会从 HTTP 请求、前端 localStorage 或项目配置文件中读取，
也不会被保存到本项目的任何源码、数据、日志或审计文件中。
"""

from __future__ import annotations

import os

ENV_NAME = "DEEPSEEK_API_KEY"
_WINDOWS_ENV_KEY = "Environment"


def read_user_env() -> str:
    """只读 Windows HKCU\\Environment；其他平台或不存在时返回空串。"""
    if os.name != "nt":
        return ""
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, _WINDOWS_ENV_KEY, 0, winreg.KEY_READ
        ) as key:
            value, _value_type = winreg.QueryValueEx(key, ENV_NAME)
    except (ImportError, OSError):
        return ""
    return value.strip() if isinstance(value, str) else ""


def resolve_api_key(env=None) -> str:
    """解析供后端使用的 Key。

    只要当前进程显式带有 DEEPSEEK_API_KEY，就使用该值（包括显式空串，
    便于临时强制进入无 Key 的本地演示模式）；否则才回退读取 Windows
    当前用户保存的环境变量。
    """
    source = os.environ if env is None else env
    if ENV_NAME in source:
        return (source.get(ENV_NAME) or "").strip()
    return read_user_env()


def key_status(env=None) -> str:
    """返回可供终端/状态页显示的描述；不包含任何密钥字符。"""
    source = os.environ if env is None else env
    if ENV_NAME in source:
        return "process" if (source.get(ENV_NAME) or "").strip() else "disabled"
    return "windows_user" if read_user_env() else "none"


def key_status_label(env=None) -> str:
    """将凭据状态码转换为面向终端/界面的中文说明文案。"""
    labels = {
        "process": "已配置（当前进程环境变量）",
        "disabled": "已禁用（当前终端显式置空，使用本地演示模式）",
        "windows_user": "已配置（Windows 当前用户环境变量）",
        "none": "未配置（可在后端终端运行 configure_backend.py 填写）",
    }
    return labels[key_status(env)]


def _broadcast_environment_change() -> None:
    """通知 Windows 新进程环境已变化；失败不影响注册表已保存的结果。"""
    if os.name != "nt":
        return
    try:
        import ctypes

        result = ctypes.c_size_t()
        ctypes.windll.user32.SendMessageTimeoutW(
            0xFFFF,  # HWND_BROADCAST
            0x001A,  # WM_SETTINGCHANGE
            0,
            "Environment",
            0x0002,  # SMTO_ABORTIFHUNG
            5000,
            ctypes.byref(result),
        )
    except Exception:
        pass


def save_user_env(value: str) -> None:
    """保存到 Windows 当前用户环境变量，供用户以后启动时由后端读取。"""
    if os.name != "nt":
        raise RuntimeError("当前系统不支持此持久保存方式，请使用后端环境变量")
    import winreg

    with winreg.CreateKeyEx(
        winreg.HKEY_CURRENT_USER, _WINDOWS_ENV_KEY, 0, winreg.KEY_SET_VALUE
    ) as key:
        winreg.SetValueEx(key, ENV_NAME, 0, winreg.REG_SZ, value)
    _broadcast_environment_change()


def clear_user_env() -> bool:
    """清除 Windows 当前用户保存的 Key；返回之前是否存在。"""
    if os.name != "nt":
        raise RuntimeError("当前系统不支持此持久保存方式")
    import winreg

    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, _WINDOWS_ENV_KEY, 0, winreg.KEY_SET_VALUE
        ) as key:
            winreg.DeleteValue(key, ENV_NAME)
    except FileNotFoundError:
        return False
    except OSError as exc:
        if getattr(exc, "winerror", None) == 2:
            return False
        raise
    _broadcast_environment_change()
    return True
