import chromadb
from sentence_transformers import SentenceTransformer


def search_vector_database():

    # 1. 初始化数据库和模型（必须和存入时保持一致）
    client = chromadb.PersistentClient(path="./chroma_db")
    collection = client.get_collection(name="shop_knowledge")
    model = SentenceTransformer("./bge-small-zh-v1.5")

    # 2. 模拟用户提问
    user_query = "我想买一套蓝色系的JK，有推荐吗？"

    # 3. 将用户的提问向量化
    query_embedding = model.encode(
        [user_query],
        normalize_embeddings=True
    ).tolist()

    # 4. 在 ChromaDB 中进行检索
    # n_results=2 表示最多返回 2 条最相似的结果
    results = collection.query(
        query_embeddings=query_embedding,
        n_results=3,
        include=["documents", "metadatas", "distances"]  # 要求返回文本、元数据和距离
    )

    # 5. 处理匹配结果并过滤置信度
    # 注意：ChromaDB 默认使用的是余弦距离（或 L2 距离），距离越小越相似。
    # 如果你用了 normalize_embeddings=True，Chroma 底层算的是“余弦相似度”（1 - 距离）。
    # 这里为了直观，我们看距离（distance）。BGE 模型的优秀匹配，distance 一般在 0.2 ~ 0.5 之间。

    THRESHOLD = 0.5  # 设定你的置信度阈值（距离小于 0.5 认为匹配度高）
    to_select_docs = []

    print(f"\n用户提问：{user_query}\n")
    # print("--- 检索结果 ---")
    # print(results)

    for i in range(len(results['ids'][0])):
        doc_text = results['documents'][0][i]
        distance = results['distances'][0][i]
        # 将距离转化为一个 0~1 的相似度分数（仅为直观展示，非严格数学换算）
        similarity_score = 1.0 - distance

        # print(f"匹配内容: {doc_text}")
        # print(f"原始距离: {distance:.4f} (相似度约: {similarity_score:.2%})")

        to_select_docs.append((doc_text, similarity_score))

    to_select_docs.sort(key=lambda item: item[1], reverse=True)

    if to_select_docs:
        prompt = f"""[Vector_Database]
(文本：{to_select_docs[0][0]},相似度：{to_select_docs[0][1]:.2f})
(文本：{to_select_docs[1][0]},相似度：{to_select_docs[1][1]:.2f})
(文本：{to_select_docs[2][0]},相似度：{to_select_docs[2][1]:.2f})
相似度在0.2以上可给出较为明确的答复，否则仅作为额外建议提供给用户"""
        print(prompt)
    return prompt
search_vector_database()
# # 6. 组装给大模型 API 的 Prompt
# if valid_docs:
#     context = "\n".join(valid_docs)
#     prompt = f"""你是一个JK制服店的导购助手。请根据以下【参考资料】回答用户的问题。
# 如果参考资料中没有相关信息，请直接回答“抱歉，我不太清楚”，不要编造。

# 【参考资料】：
# {context}

# 【用户问题】：
# {user_query}

# 请给出你的回答："""

#     print("\n--- 最终发给大模型 API 的 Prompt ---")
#     print(prompt)
#     # 接下来你可以把这个 prompt 塞给 OpenAI / DeepSeek / 文心一言 的 API

# else:
#     print("\n抱歉，没有找到相似度足够高的参考内容，建议转人工客服或告知用户暂无推荐。")
