"""尺码推荐工具（纯规则，无 IO）。

数据来源：introduction.md 中的裙装/上衣尺码表。
规则与前端 updateSizeRecommendation 保持一致，保证“页面推荐”和
“模型推荐”给出同一个答案。
"""

from __future__ import annotations

from .errors import ToolError, ToolErrorCode
from .registry import Permission, ToolSpec, register


# 裙装尺码：腰围区间（cm）、建议体重（kg）、建议身高（cm）
# 这些边界直接抄自 introduction.md，改文档时需同步修改
_SKIRT_RULES = [
    {"size": "XS", "waist_max": 62, "weight_max": 40, "height_max": 155},
    {"size": "S", "waist_max": 66, "weight_max": 45, "height_max": 160},
    {"size": "M", "waist_max": 70, "weight_max": 50, "height_max": 165},
    {"size": "L", "waist_max": 74, "weight_max": 55, "height_max": 170},
    {"size": "XL", "waist_max": 1000, "weight_max": 1000, "height_max": 1000},
]

# 上衣尺码：身高区间（cm）→ 推荐码；上衣表未给体重/腰围建议
_TOP_RULES = [
    {"size": "XS", "height_max": 155},
    {"size": "S", "height_max": 160},
    {"size": "M", "height_max": 165},
    {"size": "L", "height_max": 170},
    {"size": "XL", "height_max": 1000},
]


def _pick_by_waist(waist_cm: float) -> str:
    """按腰围选裙码：取第一个上限大于测量值的码。"""
    for rule in _SKIRT_RULES:
        if waist_cm < rule["waist_max"]:
            return rule["size"]
    return "XL"


def _pick_by_weight(weight_kg: float) -> str:
    """按体重选裙码：区间为“上限以内”，与前端 <= 语义一致。"""
    for rule in _SKIRT_RULES:
        if weight_kg <= rule["weight_max"]:
            return rule["size"]
    return "XL"


def _pick_by_height(height_cm: float) -> str:
    """按身高选裙码/上码：取第一个上限大于测量值的码。"""
    for rule in _SKIRT_RULES:
        if height_cm < rule["height_max"]:
            return rule["size"]
    return "XL"


def _pick_top_by_height(height_cm: float) -> str:
    """按身高选上衣码。"""
    for rule in _TOP_RULES:
        if height_cm < rule["height_max"]:
            return rule["size"]
    return "XL"


def check_size(args: dict) -> dict:
    """根据腰围/体重/身高给出推荐尺码。

    优先级：腰围 > 体重 > 身高（与前端一致，腰围最能反映裙装合身度）。
    参数 schema 只约束范围，三选一必填在这里补判，因为 JSON Schema 子集
    未实现 anyOf，保持校验器简单可靠。
    """
    waist = args.get("waist_cm")
    weight = args.get("weight_kg")
    height = args.get("height_cm")

    # 三个参数都缺失时无法推荐，抛结构化错误让模型补问用户
    if waist is None and weight is None and height is None:
        raise ToolError(
            ToolErrorCode.INVALID_ARGS,
            "至少需要提供腰围、体重、身高中的一项",
            "请询问用户腰围(cm)、体重(kg)或身高(cm)，再调用本工具",
        )

    basis = ""
    skirt_size = "M"
    if waist is not None:
        # 腰围优先：直接按区间匹配裙码
        basis = f"腰围 {waist}cm"
        skirt_size = _pick_by_waist(float(waist))
    elif weight is not None:
        # 次选体重
        basis = f"体重 {weight}kg"
        skirt_size = _pick_by_weight(float(weight))
    else:
        # 最后按身高
        basis = f"身高 {height}cm"
        skirt_size = _pick_by_height(float(height))

    # 上衣码仅在有身高时给出，否则说明依据不足
    top_size = _pick_top_by_height(float(height)) if height is not None else None

    return {
        "skirt_size": skirt_size,
        "top_size": top_size,
        "basis": basis,
        # 备注把文档里的调节余量写清楚，避免用户误以为必须严格卡区间
        "note": "裙子腰围支持上下约 2cm 调节；腰臀差较大建议选大一码。",
        "source": "introduction.md 尺码说明",
    }


# 参数 Schema：所有数值都限定了合理范围，防止异常值进入规则计算
CHECK_SIZE_PARAMETERS = {
    "type": "object",
    "properties": {
        # 身高范围覆盖常规成人区间
        "height_cm": {"type": "number", "minimum": 140, "maximum": 200},
        # 体重范围防止明显错误输入
        "weight_kg": {"type": "number", "minimum": 30, "maximum": 120},
        # 腰围范围与尺码表上下界对应
        "waist_cm": {"type": "number", "minimum": 50, "maximum": 100},
    },
    # 默认拒绝未声明字段，防止参数注入
    "additionalProperties": False,
}


def register_size_tools() -> None:
    """注册尺码工具。

    单独函数便于 tools/__init__.py 控制注册顺序，也便于测试时按需调用。
    """
    register(
        ToolSpec(
            name="check_size",
            description=(
                "根据身高、体重或腰围推荐 JK 制服尺码。"
                "适用于用户询问“我该穿什么码”“身高160体重45选哪个码”。"
                "不适用于查询商品库存或价格。"
                "三个参数至少提供一个，腰围优先，其次体重，最后身高。"
            ),
            parameters=CHECK_SIZE_PARAMETERS,
            handler=check_size,
            permission=Permission.PUBLIC,
            # 纯规则计算，3 秒足够（与计划中的工具分级超时一致）
            timeout_s=3.0,
            idempotent=True,
            max_items=5,
            max_chars=800,
        )
    )
