"""工具注册表。

设计原因：
    工具机制的第一步是“可被发现、可被声明”。把名称、描述、参数 Schema、
    权限级别、超时、幂等、返回上限全部收进 ToolSpec，后续执行器与
    OpenAI tools 协议都只依赖这一份声明，避免多处硬编码产生漂移。
"""

from __future__ import annotations

# dataclass 用于承载不可变的工具声明
from dataclasses import dataclass, field
# Callable 用于标注 handler 类型
from typing import Any, Callable, Dict, List, Optional
# 权限枚举复用标准库 Enum
from enum import Enum


class Permission(str, Enum):
    """工具权限级别。

    本项目全部为只读工具，默认 PUBLIC；
    INTERNAL 预留给未来内部任务（如统计、运维），HTTP 聊天入口无法冒充。
    """

    # 任何会话均可调用
    PUBLIC = "public"
    # 仅允许服务端内部调用者（caller="internal"）调用
    INTERNAL = "internal"


@dataclass
class ToolSpec:
    """单个工具的完整声明。

    字段说明（顺序即注册时最常填写的顺序）：
        name:        暴露给模型的工具名，必须唯一
        description: 决定模型“何时调用”的关键文本，要写清适用与不适用场景
        parameters:  手写 JSON Schema（dict），由 validator 负责执行
        handler:     实际执行函数，签名 handler(args: dict) -> Any
        permission:  权限级别
        timeout_s:   执行超时秒数
        idempotent:  是否幂等（只读工具为 True，用于结果复用）
        max_items:   结果列表最大条数
        max_chars:   结果序列化后的最大字符数
    """

    # 工具名（唯一键）
    name: str
    # 工具描述（模型选择工具的主要依据）
    description: str
    # 参数 JSON Schema
    parameters: Dict[str, Any]
    # 执行函数
    handler: Callable[[Dict[str, Any]], Any]
    # 权限级别，默认公开只读
    permission: Permission = Permission.PUBLIC
    # 默认 3 秒超时，避免慢查询拖垮整个对话
    timeout_s: float = 3.0
    # 默认幂等：本项目工具全部为只读
    idempotent: bool = True
    # 默认最多返回 10 条，防止把上下文塞爆
    max_items: int = 10
    # 默认最多 2000 字符，超出截断
    max_chars: int = 2000

    def to_openai_schema(self) -> dict:
        """转换成 OpenAI tools 协议要求的单条函数声明。"""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


# 全局注册表：进程内唯一，key 为工具名
REGISTRY: Dict[str, ToolSpec] = {}


def register(spec: ToolSpec) -> None:
    """注册一个工具。

    重复注册同名工具直接抛错，避免上线后“到底哪个实现生效”的歧义。
    包初始化时通过已注册集合做幂等保护，因此这里保持严格。
    """
    if not spec.name or not isinstance(spec.name, str):
        raise ValueError("工具名不能为空")
    if spec.name in REGISTRY:
        raise ValueError(f"工具已注册，禁止覆盖：{spec.name}")
    REGISTRY[spec.name] = spec


def get(name: str) -> Optional[ToolSpec]:
    """按名称查找工具声明，未注册返回 None。"""
    # 只接受字符串键，防止调用方传入对象触发不可预期行为
    if not isinstance(name, str):
        return None
    return REGISTRY.get(name)


def all_specs() -> List[ToolSpec]:
    """返回全部工具声明（按名称排序，保证输出稳定）。"""
    return [REGISTRY[key] for key in sorted(REGISTRY.keys())]


def to_openai_tools() -> List[dict]:
    """导出可直接传给 client.chat.completions.create(tools=...) 的公开工具列表。

    仅导出 Permission.PUBLIC 工具，确保 INTERNAL 工具既不对模型暴露，也在执行器侧被 E_PERMISSION 拦截。
    """
    return [
        spec.to_openai_schema()
        for spec in all_specs()
        if spec.permission == Permission.PUBLIC
    ]
