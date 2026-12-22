"""初始化穿搭搭配建议向量集合（suggestions）。

使用本地 BGE 模型将套装搭配规则写入持久化 ChromaDB，供 search_knowledge 语义检索使用。
"""

import chromadb
from sentence_transformers import SentenceTransformer

NAME = 'suggestions'

documents = [
    "[搭配建议]上衣: JK001星野蓝白水手服, 裙子: JK006经典藏青百褶裙, 风格: 经典蓝白",
    "[搭配建议]上衣: JK002樱雪粉白水手服, 裙子: JK008樱花粉格纹百褶裙, 风格: 甜美少女",
    "[搭配建议]上衣: JK003月影黑白关东襟, 裙子: JK009黑曜石黑色百褶裙, 风格: 简约沉稳黑白",
    "[搭配建议]上衣: JK004雪町藏青札幌襟, 裙子: JK007格纹灰蓝百褶裙, 风格: 复古学院",
    "[搭配建议]上衣: JK005森系奶白针织开衫, 裙子: JK006/JK007, 风格: 增加穿搭层次感",
    "[搭配建议]上衣: JK001星野蓝白水手服, 裙子: JK010雾霾蓝格纹百褶裙, 风格: 柔和蓝色系"
]

ids = [
    "outfit_001",
    "outfit_002",
    "outfit_003",
    "outfit_004",
    "outfit_005",
    "outfit_006"
]

metadatas = [
    {
        "category": "outfit",
        "top_id": "JK001",
        "skirt_id": "JK006",
        "style": "经典蓝白"
    },
    {
        "category": "outfit",
        "top_id": "JK002",
        "skirt_id": "JK008",
        "style": "甜美少女"
    },
    {
        "category": "outfit",
        "top_id": "JK003",
        "skirt_id": "JK009",
        "style": "简约沉稳"
    },
    {
        "category": "outfit",
        "top_id": "JK004",
        "skirt_id": "JK007",
        "style": "复古学院"
    },
    {
        "category": "outfit",
        "top_id": "JK005",
        "skirt_id": "JK006,JK007",
        "style": "层次搭配"
    },
    {
        "category": "outfit",
        "top_id": "JK001",
        "skirt_id": "JK010",
        "style": "柔和蓝色"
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

# TODO:在此之前，先对文本进行切分，否则相似度匹配出来只有三十几

# 写入数据库
collection.upsert(
    ids=ids,
    documents=documents,
    embeddings=embeddings,
    metadatas=metadatas
)

print(f"搭配知识{NAME}写入成功！")
