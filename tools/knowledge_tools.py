"""知识库检索工具 search_knowledge。

策略：
    1. 优先使用 ChromaDB + BGE 向量检索（与项目原有 RAG 能力一致）；
    2. 若向量依赖/模型/集合任一不可用，自动降级为 vector_text/*.md 的关键字检索，
       保证在没有 GPU、没下载模型的环境里工具仍然“真能跑”；
    3. 无论走哪条路径，都返回结构化命中列表，而不是拼好的 prompt 字符串。
"""

from __future__ import annotations

import os
import re
import threading

from .errors import ToolError, ToolErrorCode
from .registry import Permission, ToolSpec, register

# 项目根目录与知识文件目录
_BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_TEXT_DIR = os.path.join(_BASE_DIR, "vector_text")

# 文件 → 前端约定的 source 标识（与 SOURCE_LABELS 对应）
_FILE_TO_SOURCE = {
    "suggestions.md": "suggestions",
    "after_sale.md": "after_sales",
    "attention.md": "product_notes",
}

# 允许的集合名：model 只能在这三个集合里选，不能指定任意路径
_ALLOWED_COLLECTIONS = ("suggestions", "after_sales", "product_notes")

# 原始 RAG 中的相似度阈值：>=0.2 视为明确依据
_SIMILARITY_THRESHOLD = 0.2

# 向量客户端/模型采用进程级单例，避免每次请求重复加载（首次加载可能 >10s）
_VECTOR_LOCK = threading.Lock()
_VECTOR_STATE = {"client": None, "model": None, "error": None, "ready": False}


def _load_vector_backend():
    """懒加载 Chroma 客户端与 BGE 模型。

    只在第一次检索时加载；失败后记录错误并保持降级状态，
    避免每个请求都重复尝试导入/加载拖慢响应。
    """
    if _VECTOR_STATE["ready"]:
        return _VECTOR_STATE["client"], _VECTOR_STATE["model"]
    if _VECTOR_STATE["error"] is not None:
        return None, None
    with _VECTOR_LOCK:
        # 双重检查：拿到锁后可能已被其他线程初始化
        if _VECTOR_STATE["ready"]:
            return _VECTOR_STATE["client"], _VECTOR_STATE["model"]
        if _VECTOR_STATE["error"] is not None:
            return None, None
        try:
            # 延迟导入，保证未安装 chromadb 时本模块仍可被导入
            import chromadb
            from sentence_transformers import SentenceTransformer

            client = chromadb.PersistentClient(path=os.path.join(_BASE_DIR, "chroma_db"))
            existing = {collection.name for collection in client.list_collections()}
            # 任一集合缺失都不冒险使用，直接降级到文本检索
            if not set(_ALLOWED_COLLECTIONS).issubset(existing):
                raise RuntimeError("向量集合不完整")
            model = SentenceTransformer(os.path.join(_BASE_DIR, "bge-small-zh-v1.5"))
            _VECTOR_STATE.update({"client": client, "model": model, "ready": True})
        except Exception as exc:
            # 只记录异常类型与简短原因，供降级判断
            _VECTOR_STATE["error"] = f"{type(exc).__name__}: {exc}"
            return None, None
    return _VECTOR_STATE["client"], _VECTOR_STATE["model"]


def warmup() -> None:
    """预热向量后端。

    app.py 启动时在后台线程调用，避免用户第一次提问时卡在模型加载上。
    失败不抛异常，检索时会自动降级。
    """
    try:
        _load_vector_backend()
    except Exception:
        pass


def vector_status() -> dict:
    """返回向量后端的加载状态，供 /api/status 展示。

    注意：ready 表示“当前进程已完成 Chroma 客户端与 BGE 模型加载”，
    而不是仅仅“目录存在”。未预热时返回 False，预热完成后变为 True。
    """
    return {
        "ready": bool(_VECTOR_STATE["ready"]),
        "engine": "chromadb" if _VECTOR_STATE["ready"] else "local-keyword",
        "error": str(_VECTOR_STATE["error"] or ""),
    }


def _vector_search(query: str, top_k: int, collections: list) -> list:
    """在指定集合中执行向量检索，返回结构化命中列表。"""
    client, model = _load_vector_backend()
    if client is None or model is None:
        raise ToolError(
            ToolErrorCode.INTERNAL,
            "向量知识库暂不可用",
            "请改用本地知识检索或稍后重试",
        )
    # 查询向量化：与建库时保持一致，使用归一化嵌入
    embedding = model.encode([query], normalize_embeddings=True).tolist()
    hits = []
    for name in collections:
        collection = client.get_collection(name=name)
        result = collection.query(
            query_embeddings=embedding,
            n_results=top_k,
            include=["documents", "metadatas", "distances"],
        )
        # Chroma 返回的是二维列表（批量查询），这里只有一条 query，取第 0 组
        for index in range(len(result["ids"][0])):
            distance = float(result["distances"][0][index])
            similarity = 1.0 - distance
            hits.append(
                {
                    "source": name,
                    "document": result["documents"][0][index],
                    "similarity": round(similarity, 4),
                    # 元数据原样保留，前端未使用但便于调试
                    "metadata": result["metadatas"][0][index] or {},
                }
            )
    # 跨集合按相似度全局排序
    hits.sort(key=lambda item: item["similarity"], reverse=True)
    return hits[:top_k]


def _read_local_docs(sources: list) -> list:
    """读取本地知识文件，按行拆成条目。

    返回 [{source, document}]；文件缺失时跳过，不抛异常。
    """
    documents = []
    for filename, source in _FILE_TO_SOURCE.items():
        # 调用方指定了集合时只读取对应文件
        if sources and source not in sources:
            continue
        path = os.path.join(_TEXT_DIR, filename)
        if not os.path.exists(path):
            continue
        try:
            with open(path, encoding="utf-8") as handle:
                lines = handle.readlines()
        except OSError:
            continue
        for line in lines:
            text = line.strip()
            # 跳过空行；标题行也保留，便于模型理解条目归属
            if text:
                documents.append({"source": source, "document": text})
    return documents


def _keyword_score(query: str, text: str) -> float:
    """用一个轻量关键字评分近似相似度。

    做法：把查询切成 2 字滑窗，统计命中比例；再叠加原文直接包含查询的奖励。
    这不追求语义精度，只用于向量后端不可用时的可用性兜底。
    """
    # 去掉空白与标点，保留中英文与数字
    compact_query = re.sub(r"[^\w\u4e00-\u9fff]", "", query)
    compact_text = re.sub(r"[^\w\u4e00-\u9fff]", "", text)
    if not compact_query or not compact_text:
        return 0.0
    # 生成 2 字滑窗；单字查询退化为单字匹配
    grams = (
        [compact_query[i : i + 2] for i in range(len(compact_query) - 1)]
        if len(compact_query) > 1
        else [compact_query]
    )
    hit = sum(1 for gram in grams if gram in compact_text)
    score = hit / max(len(grams), 1)
    # 原文完整包含查询时给一个额外加分，拉开与其他条目的差距
    if compact_query in compact_text:
        score = min(1.0, score + 0.3)
    return score


def _local_search(query: str, top_k: int, sources: list) -> list:
    """本地关键字检索，作为向量后端的降级路径。"""
    candidates = _read_local_docs(sources)
    scored = []
    for item in candidates:
        score = _keyword_score(query, item["document"])
        if score <= 0:
            continue
        scored.append(
            {
                "source": item["source"],
                "document": item["document"],
                "similarity": round(score, 4),
                "metadata": {"engine": "local-keyword"},
            }
        )
    scored.sort(key=lambda item: item["similarity"], reverse=True)
    if not scored:
        # 没有命中时返回相似度最高的前几条（全量按原顺序），保证总有上下文
        for item in candidates[:top_k]:
            scored.append(
                {
                    "source": item["source"],
                    "document": item["document"],
                    "similarity": 0.0,
                    "metadata": {"engine": "local-keyword"},
                }
            )
    return scored[:top_k]


def search_knowledge(args: dict) -> dict:
    """检索店铺知识（搭配建议 / 售后说明 / 商品注意）。"""
    query = args.get("query", "")
    top_k = int(args.get("top_k") or 3)
    top_k = max(1, min(top_k, 5))
    # 未指定集合时检索全部三个集合
    sources = args.get("collections") or list(_ALLOWED_COLLECTIONS)

    engine = "chromadb"
    try:
        items = _vector_search(query, top_k, list(sources))
    except Exception:
        # 向量链路任何失败都降级，保证工具可用
        engine = "local-keyword"
        items = _local_search(query, top_k, list(sources))

    # 为每条命中补充“是否达到阈值”，让模型知道哪些可作为明确依据
    for item in items:
        item["reliable"] = item["similarity"] >= _SIMILARITY_THRESHOLD

    return {
        "engine": engine,
        "query": query,
        "items": items,
        "count": len(items),
    }


SEARCH_KNOWLEDGE_PARAMETERS = {
    "type": "object",
    "properties": {
        # 查询太短没有语义，太长容易夹带指令，因此限定 2..120
        "query": {"type": "string", "minLength": 2, "maxLength": 120},
        "top_k": {"type": "integer", "minimum": 1, "maximum": 5},
        "collections": {
            "type": "array",
            "minItems": 1,
            "maxItems": 3,
            "items": {"type": "string", "enum": list(_ALLOWED_COLLECTIONS)},
        },
    },
    "required": ["query"],
    "additionalProperties": False,
}


def register_knowledge_tools() -> None:
    """注册知识检索工具。"""
    register(
        ToolSpec(
            name="search_knowledge",
            description=(
                "检索店铺知识库，包括搭配建议、售后与退换说明、收货与商品注意事项。"
                "适用于用户询问“怎么搭配”“能不能退换”“裙子有气味怎么办”。"
                "不适用于检索具体商品参数（用 search_products）。"
            ),
            parameters=SEARCH_KNOWLEDGE_PARAMETERS,
            handler=search_knowledge,
            permission=Permission.PUBLIC,
            # 知识检索在进程内执行（BGE 加载成本高，子进程会重复加载），
            # 启动时已后台预热；预热完成后单次检索通常 <1 秒，8 秒用于兜底。
            timeout_s=8.0,
            idempotent=True,
            max_items=5,
            max_chars=2500,
        )
    )
