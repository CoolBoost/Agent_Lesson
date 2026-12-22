# AGENTS.md — 给 AI 的可执行操作手册

> 本文件面向代为配置/启动本项目的 AI Agent。请**按章节顺序执行**，不要跳步。
> 人类读者请优先看 [SETUP.md](SETUP.md)。

## 1. 项目身份

樱町制服馆 JK 智能购物助手：

- 后端：Flask（`app.py`，端口 5000）
- 模型：DeepSeek `deepseek-flash`（OpenAI 兼容协议；Key 可选）
- 结构化数据：SQLite（`shop.db`）
- 知识检索：ChromaDB + BGE（`chroma_db/` + `bge-small-zh-v1.5/`），不可用时自动降级为 `vector_text/*.md` 关键字检索
- 前端：原生 HTML/CSS/JS（`frontend/`，由 `webui.py` 在 5001 端口提供）
- 工具层：`tools/`，5 个只读工具（商品检索、商品详情、知识检索、尺码推荐、合计金额；最后一个为扩展性验证工具）

语言运行时：Python 3.9 及以上。**建议直接使用 Python 3.12**：官方 3.12 安装包自带 sqlite 3.49，可启用 Chroma 向量检索；Python 3.9 自带的 sqlite 往往只有 3.34，会触发自动降级（功能可用，但知识检索走本地关键字）。

## 2. 不可省略的前置事实（硬约束）

1. 所有命令必须在**仓库根目录**执行（即包含 `app.py`、`shop.db` 的这一层）。
2. 以下三项必须同时存在，缺任一项按第 7 节处理：
   - `shop.db`
   - `chroma_db/`
   - `bge-small-zh-v1.5/`
3. API Key 只允许通过环境变量 `DEEPSEEK_API_KEY` 提供。
   **禁止**把任何 `sk-` 开头的密钥写入源码、配置、文档或提交记录。
4. 不修改 `shop.db`、不删除 `chroma_db/`、不放宽 `security_tests/` 的断言。

## 3. 环境自检（逐条执行，核对期望输出）

```powershell
python --version
# 期望：Python 3.9.x 或更高

python -c "import sqlite3; print(sqlite3.sqlite_version)"
# 期望：>= 3.35.0 才能启用 ChromaDB；低于此值仍可运行（自动降级）

python -c "import flask, openai; print('deps-ok')"
# 期望：deps-ok；失败见 7.1

python -c "import chromadb, sentence_transformers; print('rag-ok')"
# 期望：rag-ok
# 若报 RuntimeError: Your system has an unsupported version of sqlite3...
# 说明 SQLite 版本过低，属预期降级，不阻塞启动

python -c "import sqlite3; print(sqlite3.connect('shop.db').execute('select count(*) from products').fetchone())"
# 期望：(10,)

python -c "import tools; print(len(tools.REGISTRY))"
# 期望：5（4 个业务工具 + 扩展验证工具 calc_total_price）

python -c "import runtime; print(runtime.find_preferred_python())"
# 期望：输出一个同时满足 sqlite>=3.35 且可导入 chromadb 的解释器路径
# 若输出为空，启动后会自动降级为本地关键字检索
```

任一条连续失败 3 条以上，停止并执行第 9 节约定。

## 4. 安装依赖

优先使用锁文件：

```powershell
py -3.12 -m pip install -r requirements-lock.txt
```

若锁文件安装失败（常见于 Python 版本差异），退回宽松约束：

```powershell
py -3.12 -m pip install -r requirements.txt
```

可选：创建项目内虚拟环境（启动脚本会优先使用它，不影响系统默认 Python）：

```powershell
py -3.12 -m venv .venv --system-site-packages
```

若 `bge-small-zh-v1.5/` 不存在，下载模型：

```powershell
modelscope download --model BAAI/bge-small-zh-v1.5 --local_dir ./bge-small-zh-v1.5
```

安装完成后重新执行第 3 节自检。

## 5. 启动

一键启动（同时拉起后端 5000 与前端 5001）：

```powershell
python __init__.py
```

`runtime.py` 会自动优选 `.venv` 或 Python 3.12+，只在启动本项目时生效，不修改系统默认解释器。
也可用 `$env:JK_PYTHON="C:\\path\\to\\python.exe"` 强制指定。

或分两个终端启动：

```powershell
python app.py      # 终端 1：后端 API
python webui.py    # 终端 2：前端页面
```

浏览器访问：`http://127.0.0.1:5001`

配置 Key（可选；不配置时聊天使用本地检索兜底）：

```powershell
$env:DEEPSEEK_API_KEY="sk-你的密钥"
```

## 6. 启动后验收（6 条，逐项确认）

1. 页面右上状态点显示「Chroma + SQLite 就绪」；若显示「SQLite 就绪 · 轻量检索」也属可用降级。
2. 右侧商品目录显示 10 件真实商品（JK001–JK010），图片可加载。
3. 尺码页输入腰围 `68`，表格高亮 M 码。
4. 发送「有没有蓝色的水手服」，回复上方出现工具调用轨迹卡片（含工具名、参数、耗时）。
5. `logs/tool_audit.jsonl` 新增了对应的工具调用记录。
6. 运行安全用例，输出 `46/46 通过`：

```powershell
python security_tests/run_all.py
```

## 7. 故障树

| 现象 / 报错原文 | 原因 | 处理 |
|---|---|---|
| `ModuleNotFoundError: No module named 'flask'`（或 openai/chromadb） | 依赖未安装 | 执行第 4 节 |
| `sqlite3.OperationalError: no such table: products` | `shop.db` 缺失或为空文件 | `/api/health` 仍返回 200，但 `/api/status`、`/api/products` 与聊天会报此错；从原目录拷回 `shop.db`，不要重新建库 |
| `OSError: [WinError 10048] ...` / `Address already in use` | 5000/5001 端口被占用 | 结束占用进程，或先停掉已在运行的服务 |
| `RuntimeError: Your system has an unsupported version of sqlite3. Chroma requires sqlite3 >= 3.35.0.` | Python 自带 sqlite 过低 | 属预期降级，功能仍可用；需要向量检索请换 Python 3.10+ |
| 页面显示「SQLite 就绪 · 轻量检索」，轨迹 engine 为 `local-keyword` | Chroma/模型不可用，或 `runtime.find_preferred_python()` 为空 | 检查第 2 节三项；安装 Python 3.12 或创建 `.venv` 后重启；缺失时即为设计好的降级路径 |
| 首次知识检索较慢（可达数十秒） | BGE 模型首次加载慢 | 等待一次预热；`app.py` 启动时已后台预热，`search_knowledge` 工具超时 8s（预热完成后单次 <1s） |
| 控制台中文乱码 | Windows 控制台编码 | 执行 `$env:PYTHONIOENCODING="utf-8"` |
| 未配置 Key 时回复带「本地检索结果」 | 无 Key 的兜底行为 | 配置 `DEEPSEEK_API_KEY` 后重启 |

## 8. 禁止事项

- 不要删除或重建 `chroma_db/`（除非明确要重建向量库）。
- 不要修改 `shop.db` 的表结构或数据。
- 不要把 `sk-` 明文写入任何文件；只从环境变量读取。
- 不要用 `pip install --upgrade` 盲升级全部依赖。
- 不要把 `USE_TOOL_CALLING=0` 的运行结果当作验收结果（那是旧路径回退开关）。
- 不要为了“让用例通过”而放宽 `security_tests/cases.py` 的断言。

## 9. 卡住时的行为约定

如果第 3 节自检连续失败 3 条以上，或启动后验收有 2 条以上不通过：

1. **停止操作**，不要自行修改业务代码或删除数据。
2. 输出三段内容：
   - 已执行过哪些命令；
   - 报错原文（完整粘贴，不要改写）；
   - 两个可选方案（例如「换 Python 3.10+」/「保持降级继续演示」）。
3. 等待人类选择后再继续。
