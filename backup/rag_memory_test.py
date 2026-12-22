import chromadb
from sentence_transformers import SentenceTransformer


def search_vector_database(query):

    # 1. 初始化数据库和模型
    client = chromadb.PersistentClient(path="./chroma_db")
    collection_names = [
        "suggestions",
        "after_sales",
        "product_notes"
    ]
    collections = {
        name: client.get_collection(name=name)
        for name in collection_names
    }
    model = SentenceTransformer("./bge-small-zh-v1.5")

    # 2. 模拟用户提问
    # user_query = "我想买一套蓝色系的JK，有推荐吗？"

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

        print(prompt)

        prompt += (
            f"\n相似度在 {THRESHOLD} 以上的内容"
            "可作为较为明确的回答依据，并且应当尽可能多的回答，禁止刻意不回答"
            "低于该阈值的内容仅作为额外参考。"
            "若全部低于{THRESHOLD}，则相似度最高的作为明确回答依据"
        )

        # print(prompt)

    else:
        prompt = "未检索到相关知识。"
        # print(prompt)

    return prompt


if __name__ == "__main__":
    search_vector_database()
