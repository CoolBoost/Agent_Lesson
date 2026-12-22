"""在项目后端终端里填写本机用户的 DeepSeek API Key。

用法（在含 app.py 的项目根目录运行）：
    py -3.12 configure_backend.py          掩码输入并保存到 Windows 当前用户环境变量
    py -3.12 configure_backend.py --status 只查看是否已配置，不显示 Key
    py -3.12 configure_backend.py --clear  清除本机当前用户保存的 Key

Key 不回显、不写项目文件、不进入压缩包，也不会被发送到本项目前端。
"""

from __future__ import annotations

import argparse
import getpass
import os
import sys

from backend_config import (
    clear_user_env,
    key_status_label,
    save_user_env,
)


def validate_key(raw: str) -> str:
    """仅做格式清理，不在报错中回显输入内容。"""
    key = (raw or "").strip()
    if not key:
        return ""
    if len(key) > 512:
        raise ValueError("输入过长，请确认只粘贴了一个 API Key")
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in key):
        raise ValueError("输入中包含空格、换行或不可见控制字符，请重新粘贴")
    return key


def main() -> int:
    """解析命令行参数并执行状态查询、清除或交互式掩码写入 Key。"""
    parser = argparse.ArgumentParser(description="后端专用的本机 DeepSeek API Key 配置")
    parser.add_argument("--status", action="store_true", help="查看配置状态（不显示 Key）")
    parser.add_argument("--clear", action="store_true", help="清除本机当前用户保存的 Key")
    args = parser.parse_args()

    if args.status:
        print("后端模型凭据：" + key_status_label())
        return 0

    if args.clear:
        if os.name != "nt":
            print("此脚本的持久保存面向 Windows；其他系统请在后端环境中设置 DEEPSEEK_API_KEY。")
            return 2
        removed = clear_user_env()
        print("已清除保存的 Key；当前内存/终端里已有的旧环境值需关闭终端后失效。" if removed else "当前用户环境变量中未保存 Key。")
        return 0

    if os.name != "nt":
        print("此脚本的持久保存面向 Windows；其他系统请在后端环境中设置 DEEPSEEK_API_KEY。")
        return 2

    print("=== 后端 API Key 配置（仅本机私密使用） ===")
    print("只保存在当前 Windows 用户的环境变量中，不写进项目文件或压缩包，也不会回显。")
    try:
        raw = getpass.getpass("请输入你自己的 DeepSeek API Key（通常以 sk- 开头；直接回车取消）: ")
        key = validate_key(raw)
    except (KeyboardInterrupt, EOFError):
        print("\n已取消，配置未修改。")
        return 130
    except ValueError as exc:
        print(f"未保存：{exc}")
        return 1

    if not key:
        print("未输入，配置未修改。")
        return 0

    try:
        save_user_env(key)
    except OSError as exc:
        print(f"保存失败（系统错误码 {getattr(exc, 'winerror', '?')}），配置未修改。")
        return 1

    print("已保存到 Windows 当前用户环境变量 DEEPSEEK_API_KEY。")
    print("后续启动：重新打开一个后端终端，进入项目根目录运行  py -3.12 __init__.py")
    print("提示：同一终端里如果还留着旧的 DEEPSEEK_API_KEY，请重开终端以加载新值。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
