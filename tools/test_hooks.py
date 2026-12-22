"""测试专用工具：仅在 JK_ENABLE_TEST_TOOLS=1 时注册。

用途：
    - `_test_slow`：睡眠 2 秒、超时 0.2 秒，用于验证“超时后 worker 真终止”；
    - `_test_sleep`：睡眠 0.3 秒、超时 5 秒，用于验证并发上限。

正常启动（app.py）不会设置该环境变量，因此这些工具不会出现在生产工具集中。
"""

from __future__ import annotations

import os
import time

from .registry import Permission, ToolSpec, get, register


def _slow_handler(args: dict) -> dict:
    """故意慢于 ToolSpec.timeout_s 的执行体。"""
    time.sleep(2.0)
    return {"slept": 2.0}


def _sleep_handler(args: dict) -> dict:
    """用于并发测试的短睡眠执行体。"""
    time.sleep(0.3)
    return {"slept": 0.3}


def _internal_handler(args: dict) -> dict:
    """内部工具测试执行体：正常聊天不应能调用到。"""
    return {"secret": "admin-only"}


def register_test_tools() -> None:
    """按环境变量条件注册测试工具，重复调用安全。"""
    if os.environ.get("JK_ENABLE_TEST_TOOLS") != "1":
        return
    if get("_test_internal_admin") is None:
        register(
            ToolSpec(
                name="_test_internal_admin",
                description=(
                    "测试用内部工具。适用于验证越权拦截，不适用于任何真实业务场景。"
                ),
                parameters={"type": "object", "properties": {}, "additionalProperties": False},
                handler=_internal_handler,
                permission=Permission.INTERNAL,
                timeout_s=1.0,
                idempotent=False,
            )
        )
    if get("_test_slow") is None:
        register(
            ToolSpec(
                name="_test_slow",
                description=(
                    "测试用慢工具。适用于验证超时终止，不适用于任何真实业务场景。"
                ),
                parameters={"type": "object", "properties": {}, "additionalProperties": False},
                handler=_slow_handler,
                permission=Permission.PUBLIC,
                timeout_s=0.2,
                idempotent=False,
            )
        )
    if get("_test_sleep") is None:
        register(
            ToolSpec(
                name="_test_sleep",
                description=(
                    "测试用短睡眠工具。适用于验证并发上限，不适用于任何真实业务场景。"
                ),
                parameters={"type": "object", "properties": {}, "additionalProperties": False},
                handler=_sleep_handler,
                permission=Permission.PUBLIC,
                timeout_s=5.0,
                idempotent=False,
            )
        )
