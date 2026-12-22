# SETUP.md — 迁移到新机器（给人读）

> 让 AI 代为配置，请让它读 [AGENTS.md](AGENTS.md)。
> 项目整体说明见 [README.md](README.md)。

## 1. 迁移清单

### 必须一起拷贝

| 项目 | 作用 | 缺了会怎样 |
|---|---|---|
| `app.py` / `product.py` / `webui.py` / `rag_memory_test.py` / `__init__.py` | 主程序 | 无法启动 |
| `backend_config.py` / `configure_backend.py` | 后端专用的本机用户 Key 配置 | 无法在本机终端保存个人 Key（也可手动设环境变量） |
| `tools/` | 工具层（注册/校验/执行/审计 + 5 个只读工具） | 聊天接口导入失败，页面降级 |
| `runtime.py` | 解释器自愈（优选 .venv / Python 3.12） | 用旧 Python 启动时知识检索降级 |
| `启动购物助手.cmd` | 双击一键启动（含依赖/数据检查） | 仍可手动 `python __init__.py` |
| `security_tests/` | 46 条安全与业务用例及报告 | 无法复现防护验证 |
| `docs/` | 防护有效性说明 | 缺少提交材料 |
| `frontend/`（含 `images/` 10 张 jpg） | 页面与商品图 | 页面无样式/无图片 |
| `shop.db` | 10 件商品的结构化数据 | 商品/状态/聊天接口报 `no such table: products`（`/api/health` 仍 200） |
| `vector_text/*.md` | 知识库原文，也是降级检索数据源 | 知识检索无内容 |
| `chroma_db/` | 向量库 | 自动降级为 `local-keyword`，状态页显示轻量检索 |
| `bge-small-zh-v1.5/` | 文本嵌入模型 | 向量检索不可用（同上，自动降级） |
| `config.yaml` | 角色设定与记忆优先级 | 系统提示缺失，回答跑偏 |
| `introduction.md` | 店铺介绍与尺码表 | 尺码/工艺说明缺失 |
| `requirements.txt` / `requirements-lock.txt` | 依赖清单 | 新机器不知道装什么 |

### 可以不拷贝

| 项目 | 原因 |
|---|---|
| `__pycache__/` | 运行时自动生成 |
| `.git/` | 版本历史，不影响运行 |
| `logs/` | 运行时自动重建，旧审计日志无需带走 |
| `.venv/` | 项目内虚拟环境，路径与本机绑定；新机器用 `py -3.12 -m venv .venv --system-site-packages` 重建，或直接依赖启动脚本自动查找 3.12 |
| `tempCodeRunnerFile.py`、`archive.txt` | 开发残留，与运行无关 |
| `.vscode/`、`.deveco/` | 编辑器/工具配置，可选 |

## 2. 拷贝方式

- **整文件夹复制**（U 盘、网盘或压缩包），不要只拷 `.py` 文件。
- `bge-small-zh-v1.5/` 通常上百 MB，压缩包整体可能数百 MB，属正常。
- 路径中尽量**避免中文和空格**（本项目原路径含中文也可运行，但部分旧版工具链可能出问题）。

## 3. 笔记本上的四步

### 第 1 步：确认 Python

```powershell
python --version
```

要求 3.9+，**建议直接安装 Python 3.12**：官方 3.12 自带 sqlite 3.49，可启用完整 Chroma 向量检索。若 `python --version` 是 3.9 且 `sqlite3.sqlite_version` 低于 3.35，功能仍可用但会自动降级为本地关键字检索。装了多个版本时可用 `py -3.12` 显式指定。

### 第 2 步：安装依赖

进入项目根目录（能看到 `app.py` 的那一层）：

```powershell
py -3.12 -m pip install -r requirements-lock.txt
```

装不上就退回宽松约束：

```powershell
py -3.12 -m pip install -r requirements.txt
```

可选：创建项目内虚拟环境（启动脚本会优先使用，不污染系统包）：

```powershell
py -3.12 -m venv .venv --system-site-packages
```

### 第 3 步：在后端终端填写自己的 Key（可选）

```powershell
py -3.12 configure_backend.py
```

脚本只让**项目使用者本人在自己的终端**里以无回显方式粘贴自己的 Key，保存到
当前 Windows 用户的环境变量 `DEEPSEEK_API_KEY`。它不写进分享压缩包、项目源码、
日志或网页；聊天网页中不提供 Key 输入框。配置后可执行
`py -3.12 configure_backend.py --status` 查看是否已配置。换到另一台电脑时由那位
使用者重新运行一次即可，不要把自己的 Key 发到群里。

不配置也能启动，聊天会使用本地检索兜底，页面仍可演示。临时的手动配置方式：

```powershell
$secureKey = Read-Host "请输入你的 DeepSeek API Key" -AsSecureString
$env:DEEPSEEK_API_KEY = [Net.NetworkCredential]::new('', $secureKey).Password
```

持久保存后请关闭旧终端并重新打开，再运行下一节启动命令；即使忘了重开，
新版本后端也会在启动时从当前 Windows 用户环境变量补读。

### 第 4 步：启动

```powershell
python __init__.py
```

或分两个终端：

```powershell
python app.py
python webui.py
```

启动时 `runtime.py` 会只在**本项目进程内**自动切换到适配 Chroma 的解释器
（优先 `.venv`，其次 Python 3.12+），系统默认 Python 不受影响。
也可用 `$env:JK_PYTHON="C:\path\to\python.exe"` 强制指定。

浏览器打开 `http://127.0.0.1:5001`。

## 4. 常见报错对照表

| 报错原文 / 现象 | 原因 | 解决 |
|---|---|---|
| `ModuleNotFoundError: No module named 'flask'`（或 openai/chromadb） | 依赖未安装 | `pip install -r requirements-lock.txt` |
| `sqlite3.OperationalError: no such table: products`（`/api/health` 仍 200） | `shop.db` 没拷或拷成空文件 | 从原机器重新拷 `shop.db`，不要重新建库 |
| `Unable to open database file` | 工作目录不对 / 权限不足 | 切到项目根目录再启动 |
| `OSError: [WinError 10048]` / `Address already in use` | 5000 或 5001 被占用 | 关掉占用进程，或先停已在运行的服务 |
| `RuntimeError: ... unsupported version of sqlite3 ... >= 3.35.0` | Python 自带 sqlite 过低 | 可继续用（自动降级）；要向量检索请换 Python 3.10+ |
| 页面状态显示「轻量检索」，轨迹 engine 为 `local-keyword` | Chroma/模型不可用，或没找到适配的 Python | 检查 `chroma_db/`、`bge-small-zh-v1.5/` 是否拷全；执行 `python -c "import runtime;print(runtime.find_preferred_python())"` 看是否有输出；没有就装 Python 3.12 或重建 `.venv` |
| BGE 模型下载超时 / 首次检索很慢 | 模型缺失或首次加载 | 用 `modelscope download --model BAAI/bge-small-zh-v1.5 --local_dir ./bge-small-zh-v1.5`，或等待预热 |
| 控制台中文乱码 | Windows 编码 | `$env:PYTHONIOENCODING="utf-8"` |
| 未配置 Key 时回复带「本地检索结果」 | 正常的兜底行为 | 在后端终端运行 `py -3.12 configure_backend.py` 填入自己的 Key，再重开终端启动；网页无需填写 |

## 5. 演示当天 checklist

- [ ] 提前 10 分钟启动 `python __init__.py`，确认 5000/5001 均可访问。
- [ ] 先跑一次 `python security_tests/run_all.py`，确认 `46/46 通过`。
- [ ] 准备 6 张截图：
  1. 状态点与架构面板（向量引擎、商品数量、优先级）
  2. 商品目录 10 件真实商品
  3. 尺码输入 68 高亮 M
  4. 聊天中的工具调用轨迹卡片（工具名/参数/耗时）
  5. 被拒参数的红色错误码（`E_INVALID_ARGS` 等）
  6. `security_tests/report.md` 的 46/46 结果
- [ ] 准备回退话术：`USE_TOOL_CALLING=0` 可切回旧单轮直答，用于说明“改造可回滚”。
- [ ] 准备降级话术：Chroma/模型不可用时自动切本地关键字检索，状态页会明确标注。
