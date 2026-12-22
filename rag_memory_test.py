"""向量知识检索的兼容封装。

改造点：
    1. 把 chromadb / sentence_transformers 的导入移入函数内部，
       这样在未安装向量依赖的环境里，app.py 仍可正常导入并启动；
    2. 去掉原来的 print(prompt)，避免污染 stdout / 干扰 SSE 日志；
    3. 依赖不可用时返回明确提示，而不是抛异常导致整个聊天接口 500。
"""


def search_vector_database(query):
    """检索三个知识集合，返回可直接拼进 system prompt 的文本。

    说明：本函数保留原签名与返回结构（字符串），供旧路径与
    app.py 的降级分支使用；新工具链路使用 tools.knowledge_tools。
    """
    try:
        # 延迟导入，未安装时进入 except 分支返回降级文案
        import chromadb
        from sentence_transformers import SentenceTransformer
    except Exception:
        return "未检索到相关知识（向量依赖未安装，已降级）。"

    # 1. 初始化数据库和模型
    client = chromadb.PersistentClient(path="./chroma_db")
    collection_names = [
        "suggestions",
        "after_sales",
        "product_notes",
    ]
    collections = {
        name: client.get_collection(name=name)
        for name in collection_names
    }
    model = SentenceTransformer("./bge-small-zh-v1.5")

    # 3. 将用户提问向量化
    query_embedding = model.encode(
        [query],
        normalize_embeddings=True
    ).tolist()

    # 4. 在三个 Collection 中分别检索
    to_select_docs = []

    for name, collection in collections.items():

        results = collection.query(
            query_embeddings=query_embedding,
            n_results=3,
            include=["documents", "metadatas", "distances"]
        )

        # 5. 收集检索结果
        for i in range(len(results["ids"][0])):

            doc_text = results["documents"][0][i]
            metadata = results["metadatas"][0][i]
            distance = results["distances"][0][i]

            similarity_score = 1.0 - distance

            to_select_docs.append({
                "document": doc_text,
                "similarity": similarity_score,
                "metadata": metadata,
                "source": name
            })

    # 6. 按照相似度进行全局排序
    to_select_docs.sort(
        key=lambda item: item["similarity"],
        reverse=True
    )

    THRESHOLD = 0.2

    if to_select_docs:

        prompt = ""

        for item in to_select_docs:

            prompt += (
                f"(来源：{item['source']}, "
                f"文本：{item['document']}, "
                f"相似度：{item['similarity']:.2f})\n"
            )

        prompt += (
            f"\n相似度在 {THRESHOLD} 以上的内容"
            "可作为较为明确的回答依据，并且应当尽可能多的回答，禁止刻意不回答"
            "低于该阈值的内容仅作为额外参考。"
            "若全部低于{THRESHOLD}，则相似度最高的作为明确回答依据"
        )

    else:
        prompt = "未检索到相关知识。"

    return prompt


if __name__ == "__main__":
    # 命令行自测：直接打印一次检索结果
    print(search_vector_database("我想买一套蓝色系的JK，有推荐吗？"))
