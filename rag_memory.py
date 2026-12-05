import chromadb
from sentence_transformers import SentenceTransformer

documents = [
    "JK001 星野蓝白水手服可以搭配 JK006 经典藏青百褶裙，形成经典的蓝白制服组合。",
    "JK002 樱雪粉白水手服可以搭配 JK008 樱花粉格纹百褶裙，增强整体甜美感。",
    "JK003 月影黑白关东襟可以搭配 JK009 黑曜石黑色百褶裙，形成简约沉稳的黑白搭配。",
    "JK004 雪町藏青札幌襟可以搭配 JK007 格纹灰蓝百褶裙，突出复古学院风。",
    "JK005 森系奶白针织开衫可以搭配 JK001 星野蓝白水手服或 JK003 月影黑白关东襟，并搭配 JK006 经典藏青百褶裙或 JK007 格纹灰蓝百褶裙，增加整体穿搭层次感。",
    "JK010 雾霾蓝格纹百褶裙适合搭配 JK001 星野蓝白水手服，形成柔和的蓝色系搭配。"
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
client = chromadb.PersistentClient(path="./chroma_db")

# 创建集合
collection = client.get_or_create_collection(
    name="shop_knowledge"
)

# 加载 Embedding 模型
model = SentenceTransformer("BAAI/bge-small-zh-v1.5")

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

print("搭配知识写入成功！")