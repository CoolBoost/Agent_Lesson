# 智能Agent系统理论与开发技术
第一组

> 迁移到新机器请先看 [SETUP.md](SETUP.md)；让 AI 代为配置请让它读 [AGENTS.md](AGENTS.md)。

樱町制服馆 JK 智能购物助手：Flask + DeepSeek + SQLite + ChromaDB，
带完整的 Agent 工具调用机制（注册 / 校验 / 执行 / 回传）与越权、注入防护。

> ChromaDB 运行期要求 `sqlite3 >= 3.35`。本项目通过 `runtime.py` **只在启动本项目时**自动优选
> `.venv` 或 Python 3.12+ 解释器，不修改系统默认 Python；直接 `python __init__.py` 即可。

## 1. 准备模型

```powershell
modelscope download --model BAAI/bge-small-zh-v1.5 --local_dir ./bge-small-zh-v1.5
```

## 2. 安装依赖

```powershell
py -3.12 -m pip install -r requirements-lock.txt
# 锁文件装不上时退回：
py -3.12 -m pip install -r requirements.txt
```

可选：创建项目内虚拟环境（不污染系统包）。启动脚本会优先使用它：

```powershell
py -3.12 -m venv .venv --system-site-packages
```

## 3. 配置 API Key（可选，只在后端终端填写）

推荐在项目根目录运行一次后端配置脚本：

```powershell
py -3.12 configure_backend.py
```

终端会用**无回显掩码输入**让你粘贴自己的 DeepSeek Key，并保存到
**当前 Windows 用户的环境变量 `DEEPSEEK_API_KEY`**，不会写进网页、项目源码、
对话记录、审计日志或分享压缩包。运行 `py -3.12 configure_backend.py --status`
可只查看是否已配置；`--clear` 可清除已保存的值。

> 网页设置里没有、也不需要填写 API Key；Key 只在后端终端配置和读取。

也可在 PowerShell 临时设置当前终端的环境变量（关闭终端即失效）：

```powershell
$secureKey = Read-Host "请输入你的 DeepSeek API Key" -AsSecureString
$env:DEEPSEEK_API_KEY = [Net.NetworkCredential]::new('', $secureKey).Password
```

Key 是可选项：未配置时，聊天会自动使用本地检索兜底，页面与工具轨迹仍可正常演示。
若当前终端显式设置空值 `DEEPSEEK_API_KEY=""`，会临时强制使用本地演示模式，即使电脑里已保存过 Key。

## 4. 启动

一键启动（Windows / Linux 通用）：

```powershell
python __init__.py
```

或分别启动：

```powershell
python app.py      # 后端 API，http://127.0.0.1:5000（会自动切换到适配 Chroma 的解释器）
python webui.py    # 前端页面，http://127.0.0.1:5001
```

启动时 `runtime.py` 会按 `.venv` → `JK_PYTHON` → 当前解释器 → `py -3.12/3.11/3.10` 的顺序
自动选择同时满足 `sqlite>=3.35` 且可导入 `chromadb` 的 Python。找不到时回退当前解释器，
功能仍可用，但向量检索降级为本地关键字检索。

浏览器打开 `http://127.0.0.1:5001`。

## 5. 安全用例与文档

```powershell
python security_tests/run_all.py
```

测试脚本与启动脚本共用同一运行时选择逻辑，会自动使用适配 Chroma 的解释器。

- 用例覆盖注册断言、越权、SQL 注入、参数越界、类型混淆、超时与并发、只读与密钥、端到端、幂等可见及 7 条业务回归，共 46 条；
- 运行后生成 `security_tests/report.md`；
- 防护设计说明见 `docs/防护有效性说明.md`；
- 工具调用审计日志位于 `logs/tool_audit.jsonl`。

## 6. 一键回退

设置 `USE_TOOL_CALLING=0` 可关闭工具调用，恢复旧的单轮直答行为：

```powershell
$env:USE_TOOL_CALLING="0"
python app.py
```

## 7. 主要接口

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/status` | 模型、向量引擎、商品数量、优先级配置 |
| GET | `/api/products` | 商品目录（10 件，含 `style_tags`） |
| GET | `/api/guide` | 尺码表、工艺说明、知识库原文 |
| POST | `/api/chat` | 非流式聊天（返回完整 answer） |
| POST | `/api/chat/stream` | SSE 流式聊天（tool_call / tool_result / retrieval / delta / done） |
| GET | `/api/health` | 健康检查（含已注册工具数量） |
| GET | `/api/test-report` | 解析 `security_tests/report.md`，供「工具验证」页展示 |

工具清单：`search_products`、`get_product_detail`、`search_knowledge`、`check_size`，
以及用于验证注册扩展性的只读工具 `calc_total_price`。一键启动推荐使用 `启动购物助手.cmd` 或 `python __init__.py`。

真实模型联调证据见 [docs/DeepSeek联调记录.md](docs/DeepSeek联调记录.md)，系统设计见 [docs/系统架构说明.md](docs/系统架构说明.md)。
