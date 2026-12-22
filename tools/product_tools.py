"""商品检索工具：search_products / get_product_detail / calc_total_price。

安全要点：
    - 所有值一律使用 sqlite3 的 ? 占位参数，绝不把用户输入拼进 SQL；
    - 参与 SQL 的列名来自代码内白名单，模型无法指定列名；
    - 商品检索在 Python 侧做同义词归一化与加权评分，SQL 只负责价格过滤；
    - LIMIT 先由 schema 限制，再在代码内夹取，双保险。
"""

from __future__ import annotations

import os
import re
import sqlite3

from .errors import ToolError, ToolErrorCode
from .registry import Permission, ToolSpec, register

# 数据库路径基于本文件位置推导，保证从任意工作目录启动都能找到 shop.db
_BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_DB_PATH = os.path.join(_BASE_DIR, "shop.db")

# 商品字段白名单：只有这些列会被 SELECT 引用
_COLUMNS = [
    "product_id",
    "name",
    "product_type",
    "color",
    "design",
    "material",
    "sizes",
    "price",
    "style",
]

# 同义词归一化表：长词优先，避免“蓝白色”先被“蓝”截断
_SYNONYMS = [
    ("蓝白色", "蓝"),
    ("浅蓝色", "蓝"),
    ("浅蓝", "蓝"),
    ("蓝色", "蓝"),
    ("蓝白", "蓝"),
    ("水手服", "水手服"),
    ("水手", "水手服"),
    ("制服", "水手服"),
    ("百褶裙", "百褶裙"),
    ("半裙", "百褶裙"),
    ("裙子", "百褶裙"),
    ("黑色", "黑"),
]

# 单次正则替换：避免“水手服→水手服→水手服服”这类级联替换
_SYNONYM_MAP = dict(_SYNONYMS)
_SYNONYM_PATTERN = re.compile(
    "|".join(re.escape(key) for key in sorted(_SYNONYM_MAP.keys(), key=len, reverse=True))
)

# 字段权重：名称 > 类型 > 颜色 > 风格/设计 > 面料
# 数值直接决定排序，写入文档便于答辩解释
_FIELD_WEIGHTS = {
    "name": 5,
    "product_type": 4,
    "color": 3,
    "style": 2,
    "design": 2,
    "material": 1,
}


def _connect() -> sqlite3.Connection:
    """打开只读连接。

    使用 URI 的 mode=ro 从数据库层再上一道保险：即使工具逻辑被改坏，
    也无法执行写操作，符合“全部只读工具”的最小权限设计。
    """
    uri = f"file:{_DB_PATH}?mode=ro"
    connection = sqlite3.connect(uri, uri=True, timeout=2.0)
    # 让查询结果可以按列名访问，便于组装结构化返回
    connection.row_factory = sqlite3.Row
    return connection


def _normalize(text: str) -> str:
    """把文本中的同义词替换为统一词，仅用于匹配，不改变原始返回数据。

    使用“一次正则替换”而不是循环 replace：长词优先且不会级联，
    例如“水手服”不会被再次匹配成“水手服服”。
    """
    return _SYNONYM_PATTERN.sub(lambda match: _SYNONYM_MAP[match.group(0)], str(text or ""))


def _row_to_product(row: sqlite3.Row) -> dict:
    """把 SQLite 行转换为前端与模型都易消费的字典。"""
    product = {column: row[column] for column in _COLUMNS}
    # 风格字段以“、/，”分隔，拆成数组便于前端渲染标签
    style_text = str(product.get("style") or "")
    product["style_tags"] = [
        part.strip()
        for part in style_text.replace("，", "、").replace("/", "、").split("、")
        if part.strip()
    ]
    return product


def _score_product(product: dict, keyword: str) -> int:
    """按字段命中情况给单件商品打分。

    评分规则（可解释）：
        名称 +5、类型 +4、颜色 +3、风格 +2、设计 +2、面料 +1。
    关键字先归一化，再判断是否包含；不做编辑距离，避免误召回。
    """
    term = _normalize(keyword)
    if not term:
        return 0
    score = 0
    for field, weight in _FIELD_WEIGHTS.items():
        if term in _normalize(str(product.get(field) or "")):
            score += weight
    return score


def search_products(args: dict) -> dict:
    """按结构化条件检索商品。

    实现分两步：
        1. SQL 只做价格区间过滤（值全部参数化）；
        2. Python 侧做类型/颜色/风格包含匹配 + 关键字加权评分排序。
    这样既保留 SQL 注入防护，又能实现可解释的相关度排序。
    """
    # 价格区间：闭区间，参数化绑定
    clauses = []
    params = []
    price_min = args.get("price_min")
    if price_min is not None:
        clauses.append("price >= ?")
        params.append(float(price_min))
    price_max = args.get("price_max")
    if price_max is not None:
        clauses.append("price <= ?")
        params.append(float(price_max))

    # 拼接 SQL：只拼接代码内固定文本，所有外部值都在 params 中
    sql = "SELECT * FROM products"
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)

    connection = _connect()
    try:
        rows = connection.execute(sql, params).fetchall()
    finally:
        # 每次调用后立即关闭，避免长期占用文件句柄
        connection.close()

    products = [_row_to_product(row) for row in rows]

    # 类型/颜色/风格过滤：归一化后做包含匹配
    for field in ("product_type", "color", "style"):
        value = args.get(field)
        if not value:
            continue
        term = _normalize(value)
        if field == "color":
            # 颜色允许匹配“颜色/名称/设计”三处：例如 JK001 的色号写作
            # “藏青白色混搭”，但名称含“蓝白”，用户说“蓝色”时应当命中。
            products = [
                item
                for item in products
                if term in _normalize(str(item.get("color") or ""))
                or term in _normalize(str(item.get("name") or ""))
                or term in _normalize(str(item.get("design") or ""))
            ]
        else:
            products = [
                item for item in products if term in _normalize(str(item.get(field) or ""))
            ]

    keyword = args.get("keyword")
    scored = []
    for product in products:
        score = _score_product(product, keyword) if keyword else 0
        # 有关键字但完全没命中任何字段时，直接排除
        if keyword and score <= 0:
            continue
        product["relevance"] = score
        scored.append(product)

    # 有关键字按相关度降序；无关键字按编号升序，保证结果稳定
    if keyword:
        scored.sort(key=lambda item: (-item["relevance"], item["product_id"]))
    else:
        scored.sort(key=lambda item: item["product_id"])

    # limit 默认 5；schema 已限制 1..10，这里再夹取一次防越界
    limit = int(args.get("limit") or 5)
    limit = max(1, min(limit, 10))
    items = scored[:limit]

    result = {
        "items": items,
        "count": len(items),
        "filters": args,
    }
    # 零命中是正常、完整的查询结果，不是工具故障。给模型的提示必须明确
    # “停止重搜并如实告知用户”，否则模型会把建议误解为自动放宽条件的授权，
    # 反复调用直到耗尽轮次。
    if not items:
        result["hint"] = (
            "没有符合条件商品；count=0 是完整结果，立即停止调用工具，"
            "如实告知用户没有符合条件的商品，可询问是否放宽颜色、风格或预算，禁止自行放宽后重搜"
        )
    return result


def get_product_detail(args: dict) -> dict:
    """按商品编号查询单件商品详情。

    product_id 已由 schema 的 ^JK\\d{3}$ 全匹配约束，
    这里仍用 ? 参数化查询，遵循“永不信任上游输入”的原则。
    """
    product_id = args.get("product_id")
    connection = _connect()
    try:
        row = connection.execute(
            "SELECT * FROM products WHERE product_id = ?",
            (product_id,),
        ).fetchone()
    finally:
        connection.close()

    if row is None:
        # 查不到时给 NOT_FOUND，而不是返回空对象让模型猜
        raise ToolError(
            ToolErrorCode.NOT_FOUND,
            f"未找到商品 {product_id}",
            "商品编号形如 JK001，可先调用 search_products 获取有效编号",
        )
    return {"product": _row_to_product(row)}


def calc_total_price(args: dict) -> dict:
    """按商品编号列表计算总价。

    用途：证明新增工具无需修改模型侧代码，`to_openai_tools()` 会自动导出。
    编号由 schema 全匹配正则约束，SQL 仍使用 ? 占位，确保只读与安全。
    """
    product_ids = list(args.get("product_ids") or [])
    if not product_ids:
        raise ToolError(
            ToolErrorCode.INVALID_ARGS,
            "至少需要一个商品编号",
            "请传入形如 JK001 的编号数组",
        )
    # 动态占位符只由列表长度决定，编号值仍全部参数化
    placeholders = ",".join("?" for _ in product_ids)
    connection = _connect()
    try:
        rows = connection.execute(
            f"SELECT * FROM products WHERE product_id IN ({placeholders})",
            product_ids,
        ).fetchall()
    finally:
        connection.close()

    found = {row["product_id"]: _row_to_product(row) for row in rows}
    # 按用户给定顺序返回，缺失编号单独列出，便于模型解释
    items = []
    missing = []
    for product_id in product_ids:
        product = found.get(product_id)
        if product is None:
            missing.append(product_id)
            continue
        items.append(
            {
                "product_id": product["product_id"],
                "name": product["name"],
                "price": product["price"],
            }
        )

    if not items:
        raise ToolError(
            ToolErrorCode.NOT_FOUND,
            "给定编号均不存在",
            "请先调用 search_products 获取有效商品编号",
        )

    total = round(sum(float(item["price"]) for item in items), 2)
    return {
        "items": items,
        "count": len(items),
        "missing": missing,
        "total": total,
        "currency": "CNY",
    }


# ---------------------------------------------------------------- schemas

SEARCH_PRODUCTS_PARAMETERS = {
    "type": "object",
    "properties": {
        "product_type": {"type": "string", "minLength": 2, "maxLength": 20},
        "color": {"type": "string", "minLength": 1, "maxLength": 20},
        "style": {"type": "string", "minLength": 2, "maxLength": 20},
        # 关键字太短容易召回噪声，因此要求至少 2 个字符
        "keyword": {"type": "string", "minLength": 2, "maxLength": 30},
        "price_min": {"type": "number", "minimum": 0, "maximum": 10000},
        "price_max": {"type": "number", "minimum": 0, "maximum": 10000},
        "limit": {"type": "integer", "minimum": 1, "maximum": 10},
    },
    "additionalProperties": False,
}

GET_PRODUCT_DETAIL_PARAMETERS = {
    "type": "object",
    "properties": {
        # 全匹配正则：只允许 JK + 三位数字，注入字符无法通过
        "product_id": {"type": "string", "pattern": r"JK\d{3}"},
    },
    "required": ["product_id"],
    "additionalProperties": False,
}

CALC_TOTAL_PRICE_PARAMETERS = {
    "type": "object",
    "properties": {
        "product_ids": {
            "type": "array",
            "minItems": 1,
            "maxItems": 10,
            # 每个元素都必须匹配商品编号格式，防止注入串混入
            "items": {"type": "string", "pattern": r"JK\d{3}"},
        }
    },
    "required": ["product_ids"],
    "additionalProperties": False,
}


def register_product_tools() -> None:
    """注册三个商品只读工具。"""
    register(
        ToolSpec(
            name="search_products",
            description=(
                "按条件检索店铺商品。适用于用户提出颜色、类型、风格、价格区间、"
                "关键字等结构化偏好时。不适用于查询尺码对照（用 check_size）、"
                "售后政策或搭配知识（用 search_knowledge）。"
                "参数均为可选，全部省略时返回前 5 条商品；零命中会返回可读建议。"
            ),
            parameters=SEARCH_PRODUCTS_PARAMETERS,
            handler=search_products,
            permission=Permission.PUBLIC,
            # 商品检索为本地 SQLite + 内存评分，5 秒足够
            timeout_s=5.0,
            idempotent=True,
            max_items=10,
            max_chars=3000,
        )
    )
    register(
        ToolSpec(
            name="get_product_detail",
            description=(
                "按商品编号（如 JK001）查询单件商品详情。"
                "适用于用户明确提到某个编号，或需要确认价格、面料、尺码列表时。"
                "不适用于模糊搜索，请改用 search_products。"
            ),
            parameters=GET_PRODUCT_DETAIL_PARAMETERS,
            handler=get_product_detail,
            permission=Permission.PUBLIC,
            # 单行查询，5 秒超时
            timeout_s=5.0,
            idempotent=True,
            max_items=1,
            max_chars=1500,
        )
    )
    register(
        ToolSpec(
            name="calc_total_price",
            description=(
                "按一组商品编号计算合计金额。适用于用户明确要求“这几件一共多少钱”"
                "或需要核对预算总额时。不适用于单件价格查询（用 get_product_detail），"
                "也不适用于按条件找商品（用 search_products）。"
            ),
            parameters=CALC_TOTAL_PRICE_PARAMETERS,
            handler=calc_total_price,
            permission=Permission.PUBLIC,
            # 最多 10 个编号的批量查询，5 秒足够
            timeout_s=5.0,
            idempotent=True,
            max_items=10,
            max_chars=1500,
        )
    )
