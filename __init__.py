from openai import OpenAI
from product import search_headers, search_all_shops

instruction = ""
content = ""

client = OpenAI(
    api_key="sk-24efd84de5124d4b83d96c4ab2d572ea",
    base_url="https://api.deepseek.com"
)

with open("./instruction.yaml") as f:
    instruction = f.read()

with open("./test.md") as f:
    content = f.read()

response = client.chat.completions.create(
    model="deepseek-chat",
    messages=[
        {"role": "system", "content": instruction},
        {"role": "system", "content": f"以下给出SQLite信息，SQLite的表头字段为：${search_headers()}"},
        {"role": "system", "content": f"[SQLite]${search_all_shops()}"},
        # {"role": "system", "content": content},
        {"role": "user", "content": "给出所有的商品信息"}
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
