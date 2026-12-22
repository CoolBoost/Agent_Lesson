"""初始化商品注意事项向量集合（product_notes）。

使用本地 BGE 模型将商品工艺与收货注意事项写入持久化 ChromaDB，供 search_knowledge 语义检索使用。
"""

import chromadb
from sentence_transformers import SentenceTransformer

NAME = "product_notes"

documents = [
    "[注意事项]新裙子可能会有一些气味，清洗后通风晾晒即可消失。",
    "[注意事项]消费者收到裙子后，请先检查商品是否存在质量问题，并试穿确认尺码是否合适。确认裙子没有问题、尺寸合适后，再拆除定位线和吊牌。",
    "[注意事项]商品做不到完全完美，可能会存在一些线头，可以自行剪掉；走线有时也不够平整。对商品细节要求较高的消费者请谨慎购买，此类情况不属于售后范围。",
    "[注意事项]布料在生产过程中可能会出现细小结点、轻微抽丝或轻微污渍。这些情况在生产过程中无法完全避免，不属于质量问题，介意者请谨慎购买。",
    "[注意事项]裙子为手工制作，可能会出现不同程度的格子不对齐情况，但不影响正常穿着效果。",
    "[注意事项]裙子下摆有挑边和锁边线，由于面料比较厚，压褶时可能会产生压印和细小针孔，浅色款较为明显，但远观不影响整体效果。",
    "[注意事项]裙子采用折叠方式放入盒子发出，可能会出现不同程度的折皱，熨烫一下即可恢复，介意折皱的消费者请谨慎购买。"
]

ids = [
    "product_notes_001",
    "product_notes_002",
    "product_notes_003",
    "product_notes_004",
    "product_notes_005",
    "product_notes_006",
    "product_notes_007"
]

metadatas = [
    {
        "category": "product_notes",
        "topic": "新衣气味",
        "priority": 2
    },
    {
        "category": "product_notes",
        "topic": "商品检查与试穿",
        "priority": 1
    },
    {
        "category": "product_notes",
        "topic": "线头与走线",
        "priority": 2
    },
    {
        "category": "product_notes",
        "topic": "面料瑕疵",
        "priority": 2
    },
    {
        "category": "product_notes",
        "topic": "手工制作与格子对齐",
        "priority": 2
    },
    {
        "category": "product_notes",
        "topic": "压褶印与针孔",
        "priority": 2
    },
    {
        "category": "product_notes",
        "topic": "商品折皱",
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

print(f"商品注意事项 {NAME} 写入成功！")