"""tools 包初始化：一次性注册全部内置只读工具。

导入本包即完成注册，调用方只需 `import tools` 后使用
`tools.REGISTRY` / `tools.execute`。

注意：注册是幂等的（检测到已有工具就跳过），因为测试或热重载可能
重复执行模块顶层代码，而 registry.register 对同名工具是严格拒绝的。
"""

from __future__ import annotations

from .registry import (
    REGISTRY,
    Permission,
    ToolSpec,
    all_specs,
    get,
    register,
    to_openai_tools,
)
from .executor import ExecutionContext, execute
from .errors import ToolError, ToolErrorCode, error_payload, ok_payload
from .validator import validate

# 具体工具模块
from . import knowledge_tools, product_tools, size_tools, test_hooks


def _register_builtin_tools() -> None:
    """注册内置工具；已注册则跳过，保证重复导入安全。"""
    # 只要注册表非空，就认为初始化已完成（本项目工具集合固定）
    if REGISTRY:
        return
    register_size_tools = size_tools.register_size_tools
    register_product_tools = product_tools.register_product_tools
    register_knowledge_tools = knowledge_tools.register_knowledge_tools
    # 注册顺序只影响 to_openai_tools 的稳定排序，不影响功能
    register_size_tools()
    register_product_tools()
    register_knowledge_tools()
    # 仅当 JK_ENABLE_TEST_TOOLS=1 时注册测试钩子（默认不注册）
    test_hooks.register_test_tools()


# 模块导入时立即完成注册
_register_builtin_tools()


__all__ = [
    "REGISTRY",
    "Permission",
    "ToolSpec",
    "all_specs",
    "get",
    "register",
    "to_openai_tools",
    "ExecutionContext",
    "execute",
    "ToolError",
    "ToolErrorCode",
    "error_payload",
    "ok_payload",
    "validate",
    "knowledge_tools",
    "product_tools",
    "size_tools",
]
