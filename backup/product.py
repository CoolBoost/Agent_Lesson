
import sqlite3

# 1. 连接数据库
conn = sqlite3.connect("shop.db")
cursor = conn.cursor()

def search_headers():
    cursor.execute("PRAGMA table_info(products)")
    columns = cursor.fetchall()
    column_names = [col[1] for col in columns]
    # print(column_names)
    return column_names

def search_all_shops():
    # 6. 查询所有商品
    cursor.execute("""
    SELECT * FROM products
    ORDER BY product_id
    """)

    results = cursor.fetchall()

    # print("========== 商品信息 ==========")

    # for product in results:
    #     print(f"""
    # 商品编号：{product[0]}
    # 商品名称：{product[1]}
    # 商品类型：{product[2]}
    # 颜色：{product[3]}
    # 设计特点：{product[4]}
    # 面料：{product[5]}
    # 尺码：{product[6]}
    # 售价：{product[7]} 元
    # 风格：{product[8]}
    # --------------------------------
    # """)

    # # 7. 统计商品数量
    # cursor.execute("SELECT COUNT(*) FROM products")
    # count = cursor.fetchone()[0]

    # print(f"当前数据库共有 {count} 件商品")
    # print(results)

    # 8. 关闭数据库
    conn.close()
    return results


if __name__ == "__main__":
    # 2. 创建商品表
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS products (
        product_id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        product_type TEXT,
        color TEXT,
        design TEXT,
        material TEXT,
        sizes TEXT,
        price REAL,
        style TEXT
    )
    """)

    # 3. 商品数据
    products = [
        (
            "JK001", "星野蓝白水手服", "水手服上衣",
            "藏青白色混搭",
            "白色翻领搭配藏青色主体，配有双白色领线",
            "聚酯纤维混纺", "XS、S、M、L、XL", 128,
            "经典、清新、日系校园风"
        ),
        (
            "JK002", "樱雪粉白水手服", "水手服上衣",
            "浅粉白色混搭",
            "浅粉色主体搭配白色水手领，整体配色柔和",
            "聚酯纤维混纺", "XS、S、M、L、XL", 138,
            "甜美、温柔、少女风"
        ),
        (
            "JK003", "月影黑白关东襟", "关东襟水手服上衣",
            "黑色、白色",
            "黑色主体搭配白色关东襟，采用简洁的领口线条",
            "棉涤混纺", "XS、S、M、L、XL", 148,
            "沉稳、大气、英伦女仆风"
        ),
        (
            "JK004", "雪町藏青札幌襟", "札幌襟水手服上衣",
            "藏青白混搭",
            "采用较宽的札幌襟设计，搭配白色领线",
            "聚酯纤维", "XS、S、M、L、XL", 158,
            "复古、经典、学院风"
        ),
        (
            "JK005", "森系奶白针织开衫", "针织开衫",
            "奶白色",
            "宽松版型，适合搭配水手服和百褶裙",
            "针织混纺", "XS、S、M、L、XL", 119,
            "温柔、休闲、森系"
        ),
        (
            "JK006", "经典藏青百褶裙", "纯色百褶裙",
            "藏青色",
            "标准百褶设计，褶皱均匀，适合搭配多种制服上衣",
            "聚酯纤维", "XS、S、M、L、XL", 99,
            "经典、百搭"
        ),
        (
            "JK007", "格纹灰蓝百褶裙", "格纹百褶裙",
            "灰蓝格纹",
            "灰蓝色格纹设计，适合搭配白色、藏青色制服上衣",
            "聚酯纤维", "XS、S、M、L、XL", 109,
            "复古、学院风"
        ),
        (
            "JK008", "樱花粉格纹百褶裙", "格纹百褶裙",
            "浅粉色、白色",
            "采用浅粉色与白色相结合的格纹设计，整体配色柔和，适合搭配浅色水手服",
            "聚酯纤维", "XS、S、M、L、XL", 119,
            "甜美、清新、少女风"
        ),
        (
            "JK009", "黑曜石黑色百褶裙", "纯色百褶裙",
            "黑色",
            "采用经典黑色设计，裙身简洁大方，适合搭配黑白色系制服上衣",
            "聚酯纤维", "XS、S、M、L、XL", 105,
            "沉稳、大气、英伦女仆风"
        ),
        (
            "JK010", "雾霾蓝格纹百褶裙", "格纹百褶裙",
            "雾霾蓝、灰色",
            "采用低饱和度蓝灰色格纹设计，整体风格柔和，适合搭配白色、藏青色制服上衣",
            "聚酯纤维", "XS、S、M、L、XL", 115,
            "温柔、复古、淡雅风"
        )
    ]

    # 4. 批量插入或更新商品
    cursor.executemany("""
    INSERT OR REPLACE INTO products
    (product_id, name, product_type, color, design,
    material, sizes, price, style)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, products)

    # 5. 提交事务
    conn.commit()
    print("插入数据库操作成功执行！")
    search_headers()
    search_all_shops()
