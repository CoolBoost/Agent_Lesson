"""零依赖 JSON Schema 子集校验器。

为什么自己写：
    - 计划要求不新增第三方依赖，而工具参数校验只需要 Schema 的一个子集；
    - 自己实现可以精确控制“布尔值不算整数”“字符串数字不算数字”等严格语义，
      这正是防类型混淆攻击的关键。

支持的约束：
    type / properties / required / additionalProperties / enum /
    minimum / maximum / minLength / maxLength / pattern / minItems / maxItems / items
"""

from __future__ import annotations

import re


# 允许出现在 schema 中的类型名，防止拼写错误静默通过
_ALLOWED_TYPES = {"object", "string", "number", "integer", "boolean", "array", "null"}


def _type_matches(value, expected: str) -> bool:
    """严格判定一个 Python 值是否属于 JSON Schema 的某个类型。

    特别注意：
        - bool 是 int 的子类，所以必须先排除，避免 True 被当成 integer；
        - 字符串 "5" 属于 string，不满足 number/integer；
        - Python 3.9 的 int/float 统一按 JSON 数字处理。
    """
    # 布尔值只满足 boolean，不允许冒充整数或数字
    if expected == "boolean":
        return isinstance(value, bool)
    # 其余类型判定前先挡掉布尔值，保证严格性
    if isinstance(value, bool):
        return False
    if expected == "integer":
        # 只接受真正的 int；float 即使 5.0 也视为不符合整数语义
        return isinstance(value, int)
    if expected == "number":
        # number 同时接受 int 与 float
        return isinstance(value, (int, float))
    if expected == "string":
        return isinstance(value, str)
    if expected == "array":
        return isinstance(value, list)
    if expected == "object":
        return isinstance(value, dict)
    if expected == "null":
        return value is None
    # 未知类型名一律视为不匹配，宁可误拒也不放过
    return False


def _describe_type(expected: str) -> str:
    """把 JSON Schema 类型名翻译成中文，用于错误提示。"""
    labels = {
        "object": "对象",
        "string": "字符串",
        "number": "数字",
        "integer": "整数",
        "boolean": "布尔值",
        "array": "数组",
    }
    return labels.get(expected, expected)


def _validate_node(value, schema: dict, path: str) -> str:
    """递归校验任意节点，返回空串表示通过，否则返回中文错误说明。

    path 记录字段路径（如 "price_min" 或 "items[0].id"），
    让模型能精确定位是哪个参数出了问题。
    """
    # schema 必须是字典，否则属于工具注册时的开发错误，直接判失败
    if not isinstance(schema, dict):
        return f"字段 {path or '参数'} 的 schema 定义非法"

    # ---------- type：类型校验 ----------
    expected_type = schema.get("type")
    if expected_type is not None:
        # 允许 type 写成数组（如 ["string", "null"]），任一匹配即可
        if isinstance(expected_type, list):
            if not any(_type_matches(value, item) for item in expected_type if item in _ALLOWED_TYPES):
                return (
                    f"字段 {path or '参数'} 类型不符合要求，当前值 {value!r}，"
                    f"期望 {'/'.join(_describe_type(str(t)) for t in expected_type)}"
                )
        else:
            if expected_type not in _ALLOWED_TYPES:
                return f"字段 {path or '参数'} 的 schema 类型名非法：{expected_type}"
            if not _type_matches(value, expected_type):
                return (
                    f"字段 {path or '参数'} 必须为{_describe_type(expected_type)}，"
                    f"当前值 {value!r}"
                )
            # 类型已经确定，可以按类型进入更细的约束检查

    # ---------- enum：枚举白名单 ----------
    enum_values = schema.get("enum")
    if enum_values is not None:
        # 用 == 比较而不是 in，避免 1 与 True 被混为一谈
        if not any(value == item and type(value) is type(item) for item in enum_values):
            return f"字段 {path or '参数'} 只能取 {enum_values} 之一，当前值 {value!r}"

    # ---------- 数值边界 ----------
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            return f"字段 {path or '参数'} 必须 >= {schema['minimum']}，当前 {value}"
        if "maximum" in schema and value > schema["maximum"]:
            return f"字段 {path or '参数'} 必须 <= {schema['maximum']}，当前 {value}"

    # ---------- 字符串长度与正则 ----------
    if isinstance(value, str):
        if "minLength" in schema and len(value) < schema["minLength"]:
            return f"字段 {path or '参数'} 长度至少 {schema['minLength']}，当前 {len(value)}"
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            return f"字段 {path or '参数'} 长度最多 {schema['maxLength']}，当前 {len(value)}"
        if "pattern" in schema:
            # 必须用 fullmatch，防止 " JK001x" 之类带前后缀的字符串蒙混过关
            if re.fullmatch(schema["pattern"], value) is None:
                return f"字段 {path or '参数'} 格式非法，需匹配 {schema['pattern']}，当前 {value!r}"

    # ---------- 数组长度与元素 ----------
    if isinstance(value, list):
        if "minItems" in schema and len(value) < schema["minItems"]:
            return f"字段 {path or '参数'} 至少包含 {schema['minItems']} 项，当前 {len(value)}"
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            return f"字段 {path or '参数'} 最多包含 {schema['maxItems']} 项，当前 {len(value)}"
        item_schema = schema.get("items")
        if isinstance(item_schema, dict):
            # 逐项校验，路径带上下标方便定位
            for index, item in enumerate(value):
                item_error = _validate_node(item, item_schema, f"{path}[{index}]")
                if item_error:
                    return item_error

    # ---------- 对象：必需字段、声明字段、额外字段 ----------
    if isinstance(value, dict):
        required = schema.get("required") or []
        for key in required:
            if key not in value:
                return f"缺少必填字段 {path + '.' if path else ''}{key}"

        properties = schema.get("properties") or {}
        # 默认拒绝未声明字段（安全优先）；若某工具确实需要扩展字段须显式放开
        allow_extra = schema.get("additionalProperties", False)
        for key, item in value.items():
            # 字段名本身必须为字符串，虽然 JSON 保证了这一点，但内部调用仍要防
            if not isinstance(key, str):
                return f"字段名必须为字符串，当前 {key!r}"
            if key in properties:
                child_path = f"{path}.{key}" if path else key
                child_error = _validate_node(item, properties[key], child_path)
                if child_error:
                    return child_error
            elif allow_extra is False:
                # 未声明字段直接拒绝，这是防“多余参数注入”的第一道闸
                return f"不允许出现未声明字段：{path + '.' if path else ''}{key}"
            elif isinstance(allow_extra, dict):
                # 支持 additionalProperties 写成 schema 的用法（当前工具未使用，保留扩展性）
                child_path = f"{path}.{key}" if path else key
                child_error = _validate_node(item, allow_extra, child_path)
                if child_error:
                    return child_error

    # 全部约束通过
    return ""


def validate(payload, schema: dict) -> tuple:
    """对外唯一入口。

    返回：
        (True, "")           校验通过
        (False, "中文原因")   校验失败，原因可直接作为 hint 回传模型
    """
    # schema 本身必须为字典
    if not isinstance(schema, dict):
        return False, "参数 schema 定义非法"
    # 从根节点开始递归校验，path 为空表示顶层参数
    message = _validate_node(payload, schema, "")
    if message:
        return False, message
    return True, ""
