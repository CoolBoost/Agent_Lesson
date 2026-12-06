from openai import OpenAI
from product import search_headers, search_all_shops
from rag_memory_test import search_vector_database

config = ""
content = ""
sqlite_headers = search_headers()
sqlite_datas = search_all_shops()

client = OpenAI(
    api_key="sk-24efd84de5124d4b83d96c4ab2d572ea",
    base_url="https://api.deepseek.com"
)

with open("./config.yaml") as f:
    config = f.read()

with open("./introduction.md") as f:
    content = f.read()

query = "给出所有的商品信息"

while True:
    query = input('请输入您的问题：\n')
    response = client.chat.completions.create(
        model="deepseek-chat",
        messages=[
            {"role": "system", "content": f"[Config]{config}"},
            {"role": "system", "content": f"以下给出SQLite信息，SQLite的表头字段为：${sqlite_headers}"},
            {"role": "system", "content": f"[SQLite]${sqlite_datas}"},
            {"role": "system", "content": f"[Vector_Database]{search_vector_database(query)}"},
            {"role": "user", "content": query}
        ],
        temperature=0.7,
        stream=True,
        reasoning_effort="none"
    )

    for chunk in response:
        content = chunk.choices[0].delta.content
        if content:
            print(content, end="", flush=True)
    print()
