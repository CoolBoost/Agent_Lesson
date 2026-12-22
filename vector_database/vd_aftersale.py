"""初始化售后政策向量集合（after_sales）。

使用本地 BGE 模型将售后说明写入持久化 ChromaDB，供 search_knowledge 语义检索使用。
"""

import chromadb
from sentence_transformers import SentenceTransformer

NAME = "after_sales"

documents = [
    "[售后政策]消费者收到商品后，应先检查商品是否存在质量问题。",
    "[售后政策]建议消费者先试穿商品，确认尺码是否合适。确认商品没有问题后，再拆除商品的定位线和吊牌。",
    "[售后政策]商品是否支持退换货，应以店铺实际售后政策为准。",
    "[售后政策]如果消费者收到的商品存在明显质量问题，可以及时联系店铺客服进行处理。",
    "[售后政策]商品的颜色可能因拍摄光线、显示设备不同而存在轻微色差，具体颜色以实物为准。"
]

ids = [
    "after_sales_001",
    "after_sales_002",
    "after_sales_003",
    "after_sales_004",
    "after_sales_005"
]

metadatas = [
    {
        "category": "after_sales",
        "topic": "商品检查",
        "priority": 2
    },
    {
        "category": "after_sales",
        "topic": "试穿与吊牌",
        "priority": 2
    },
    {
        "category": "after_sales",
        "topic": "退换货政策",
        "priority": 1
    },
    {
        "category": "after_sales",
        "topic": "质量问题",
        "priority": 1
    },
    {
        "category": "after_sales",
        "topic": "商品色差",
        "priority": 2
    }
]

# 初始化数据库
client = chromadb.PersistentClient(path="/home/coolboost/agent/chroma_db")

# 创建集合
collection = client.get_or_create_collection(
    name=NAME
)

# 加载 Embedding 模型
model = SentenceTransformer("/home/coolboost/agent/bge-small-zh-v1.5")

# 生成文本向量
embeddings = model.encode(
    documents,
    normalize_embeddings=True
).tolist()

# 写入数据库
collection.upsert(
    ids=ids,
    documents=documents,
    embeddings=embeddings,
    metadatas=metadatas
)

print(f"售后知识 {NAME} 写入成功！")