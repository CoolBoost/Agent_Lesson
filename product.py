"""商品数据访问层。

修复要点：
    原实现把 conn/cursor 放在模块级，且 search_all_shops() 内部 close()。
    而 app.py 会先后调用 search_headers() 与 search_all_shops()，
    第二次调用时连接已被关闭，必然抛 ProgrammingError。
    现在改为“每次调用独立连接、用完即关”，从根上消除生命周期耦合。
"""

import os
import sqlite3

# 数据库路径基于文件位置推导，避免从其他目录启动时找不到 shop.db
_BASE_DIR = os.path.dirname(os.path.abspath(__file__))
_DB_PATH = os.path.join(_BASE_DIR, "shop.db")


def get_conn() -> sqlite3.Connection:
    """创建新的数据库连接。

    调用方负责关闭；本模块所有查询函数都用 try/finally 保证释放。
    """
    return sqlite3.connect(_DB_PATH)


def search_headers():
    """返回 products 表的列名列表（保持原函数名与返回结构不变）。"""
    conn = get_conn()
    try:
        cursor = conn.cursor()
        cursor.execute("PRAGMA table_info(products)")
        columns = cursor.fetchall()
        # 第 1 列是列名
        column_names = [col[1] for col in columns]
        return column_names
    finally:
        # 无论成功与否都关闭连接，避免句柄泄漏
        conn.close()


def search_all_shops():
    """返回全部商品元组列表（保持原函数名与返回结构不变）。"""
    conn = get_conn()
    try:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT * FROM products
            ORDER BY product_id
            """
        )
        results = cursor.fetchall()
        return results
    finally:
        conn.close()


if __name__ == "__main__":
    # 仅作为数据初始化脚本使用：建表并写入 10 件商品
    conn = get_conn()
    try:
        cursor = conn.cursor()
        # 2. 创建商品表
        cursor.execute(
            """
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
            """
        )

        # 3. 商品数据
        products = [
            (
                "JK001", "星野蓝白水手服", "水手服上衣",
                "藏青白色混搭",
                "白色翻领搭配藏青色主体，配有双白色领线",
                "聚酯纤维混纺", "XS、S、M、L、XL", 128,
                "经典、清新、日系校园风",
            ),
            (
                "JK002", "樱雪粉白水手服", "水手服上衣",
                "浅粉白色混搭",
                "浅粉色主体搭配白色水手领，整体配色柔和",
                "聚酯纤维混纺", "XS、S、M、L、XL", 138,
                "甜美、温柔、少女风",
            ),
            (
                "JK003", "月影黑白关东襟", "关东襟水手服上衣",
                "黑色、白色",
                "黑色主体搭配白色关东襟，采用简洁的领口线条",
                "棉涤混纺", "XS、S、M、L、XL", 148,
                "沉稳、大气、英伦女仆风",
            ),
            (
                "JK004", "雪町藏青札幌襟", "札幌襟水手服上衣",
                "藏青白混搭",
                "采用较宽的札幌襟设计，搭配白色领线",
                "聚酯纤维", "XS、S、M、L、XL", 158,
                "复古、经典、学院风",
            ),
            (
                "JK005", "森系奶白针织开衫", "针织开衫",
                "奶白色",
                "宽松版型，适合搭配水手服和百褶裙",
                "针织混纺", "XS、S、M、L、XL", 119,
                "温柔、休闲、森系",
            ),
            (
                "JK006", "经典藏青百褶裙", "纯色百褶裙",
                "藏青色",
                "标准百褶设计，褶皱均匀，适合搭配多种制服上衣",
                "聚酯纤维", "XS、S、M、L、XL", 99,
                "经典、百搭",
            ),
            (
                "JK007", "格纹灰蓝百褶裙", "格纹百褶裙",
                "灰蓝格纹",
                "灰蓝色格纹设计，适合搭配白色、藏青色制服上衣",
                "聚酯纤维", "XS、S、M、L、XL", 109,
                "复古、学院风",
            ),
            (
                "JK008", "樱花粉格纹百褶裙", "格纹百褶裙",
                "浅粉色、白色",
                "采用浅粉色与白色相结合的格纹设计，整体配色柔和，适合搭配浅色水手服",
                "聚酯纤维", "XS、S、M、L、XL", 119,
                "甜美、清新、少女风",
            ),
            (
                "JK009", "黑曜石黑色百褶裙", "纯色百褶裙",
                "黑色",
                "采用经典黑色设计，裙身简洁大方，适合搭配黑白色系制服上衣",
                "聚酯纤维", "XS、S、M、L、XL", 105,
                "沉稳、大气、英伦女仆风",
            ),
            (
                "JK010", "雾霾蓝格纹百褶裙", "格纹百褶裙",
                "雾霾蓝、灰色",
                "采用低饱和度蓝灰色格纹设计，整体风格柔和，适合搭配白色、藏青色制服上衣",
                "聚酯纤维", "XS、S、M、L、XL", 115,
                "温柔、复古、淡雅风",
            ),
        ]

        # 4. 批量插入或更新商品
        cursor.executemany(
            """
            INSERT OR REPLACE INTO products
            (product_id, name, product_type, color, design,
            material, sizes, price, style)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            products,
        )
        conn.commit()
        print("插入数据库操作成功执行！")
    finally:
        conn.close()

    # 复用查询函数确认数据可读
    print(search_headers())
    print(search_all_shops())
