"""WebUI 静态服务器。

执行本文件即可启动一个静态文件服务器，用于访问 frontend 文件夹中的
index.html 页面：

    python webui.py

    from webui import start_webui
    start_webui()                      # 默认 http://127.0.0.1:5001
    start_webui(port=8080)             # 指定端口
    start_webui(open_browser=False)    # 不自动打开浏览器
"""

from __future__ import annotations

import os
import threading
import webbrowser

from flask import Flask, send_from_directory

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FRONTEND_DIR = os.path.join(BASE_DIR, "frontend")
IMAGES_DIR = os.path.join(FRONTEND_DIR, "images")

app = Flask(__name__, static_folder=FRONTEND_DIR, static_url_path="")


@app.route("/")
def index():
    """返回前端入口页面 index.html。"""
    return send_from_directory(FRONTEND_DIR, "index.html")


@app.route("/images/<path:filename>")
def images(filename: str):
    """将 frontend/images 中的图片作为静态资源提供（如 /images/JK001.jpg）。"""
    return send_from_directory(IMAGES_DIR, filename)


@app.route("/<path:filename>")
def static_files(filename: str):
    """返回 frontend 文件夹中的静态资源（app.js、styles.css、images 等）。"""
    return send_from_directory(FRONTEND_DIR, filename)


def start_webui(
    host: str = "127.0.0.1",
    port: int = 5001,
    debug: bool = False,
    open_browser: bool = True,
) -> None:
    """启动 WebUI 静态服务器。

    参数：
        host: 监听地址，默认仅本机可访问。
        port: 监听端口，默认 5001,
        debug: 是否开启 Flask 调试模式（默认关闭）。
        open_browser: 是否在服务启动后自动打开浏览器。

    说明：
        该函数会阻塞当前线程，直到服务停止（Ctrl+C）。
    """
    url = f"http://{host}:{port}/"
    print("=" * 60)
    print("  樱町制服馆 · JK 智能购物助手 WebUI")
    print(f"  访问地址: {url}")
    print("  停止服务: Ctrl+C")
    print("=" * 60)

    # __init__.py 会注入 JK_NO_BROWSER=1，避免前后端各开一次浏览器；
    # 单独运行 python webui.py 时仍保持自动打开。
    if open_browser and os.environ.get("JK_NO_BROWSER") != "1":
        # 稍等片刻，等服务真正开始监听后再打开浏览器
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()

    app.run(host=host, port=port, debug=debug, use_reloader=False)


if __name__ == "__main__":
    start_webui()
