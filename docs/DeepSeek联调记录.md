# DeepSeek 真实联调记录（LIVE01–LIVE05）

- 联调时间：2026-12-16 20:44（本地时间）
- 模型：`deepseek-flash`（`https://api.deepseek.com`）
- 环境：Python 3.12.10 / sqlite 3.49.1 / chromadb 1.5.9
- 方式：每题独立 `session_id`，正常发送，**不强制工具**；通过 `/api/chat/stream` 获取 SSE 事件
- 判定证据：`tool_call` 参数正确、目标工具 `tool_result.ok=true`、唯一 `done`、`logs/tool_audit.jsonl` 对应记录、`mode=tool`

> 本记录只保留摘要，不记录请求头、Authorization、API Key 或完整对话内容。

| 题号 | 时间/模型 | 实际工具与关键参数 | 工具结果关键字段 | 最终回答摘要 | mode / engine | 判定 |
|---|---|---|---|---|---|---|
| LIVE01 | 20:44:42 / deepseek-flash | `search_products`<br>`{"product_type":"水手服","color":"蓝白","price_max":130}` | `items[0]=JK001`，`price=128.0` | 推荐 JK001 星野蓝白水手服，128 元，在 130 元预算内；未出现 138/148 款式 | `tool` / `sqlite` | 通过 |
| LIVE02 | 20:44:44 / deepseek-flash | `get_product_detail`<br>`{"product_id":"JK008"}` | `name=樱花粉格纹百褶裙`，`price=119.0` | 报出 JK008 售价 119 元、浅粉白格纹、XS–XL | `tool` / —（未触发检索事件） | 通过 |
| LIVE03 | 20:44:45 / deepseek-flash | `check_size`<br>`{"waist_cm":68}` | `skirt_size=M`，`basis=腰围 68cm` | 推荐半身裙 M 码，说明 66–70cm 区间与 ±2cm 调节 | `tool` / — | 通过 |
| LIVE04 | 20:44:49 / deepseek-flash | `search_knowledge`<br>`{"query":"收到商品有明显质量问题 退换 售后处理流程","top_k":3,"collections":["after_sales"]}`<br>辅助：`get_product_detail JK008`、`search_knowledge product_notes` | `engine=chromadb`，命中售后说明；目标工具 `ok=true` | 建议联系客服、保留吊牌/定位线、区分折皱等非质量问题；未推荐其它商品（仅提及用户所问 JK008） | `tool` / `chromadb` | 通过 |
| LIVE05 | 20:44:51 / deepseek-flash | `calc_total_price`<br>`{"product_ids":["JK001","JK006"]}` | `items=[JK001 128.0, JK006 99.0]`，`total=227.0` | 两件各买一件合计 227 元，并说明蓝白 + 藏青搭配 | `tool` / — | 通过 |

## 结论

- 5 题全部命中目标工具，`tool_result.ok=true`，`done` 唯一，`mode=tool`；
- LIVE04 的检索引擎为 `chromadb`，证明真实向量检索参与；
- 审计日志可见对应调用（`logs/tool_audit.jsonl`，20:44:42–20:44:51）；
- 模型未被强制工具，均自主选择工具，符合“真实模型自主选择”的验收口径。

## 补充回归：预算不足场景（DSML 泄露修复）

- 时间：2026-12-16 22:10
- 模型：`deepseek-flash`
- 触发问题：提问「100 元以内有蓝白水手服吗？」时，`search_products` 返回 `count=0`；模型继续放宽条件重试，3 轮工具循环耗尽后，强制收尾请求未带 `tools`，模型把 `<|DSML|...>` 内部工具标记当正文输出。Harness 记录中 2/2 复现。

**修复内容：**

1. `search_products` 返回 `count=0` 时立即停止工具循环，用确定性文案告知“没有符合”，不再允许模型反复放宽条件。
2. 工具轮数用尽时，根据最后一次工具结果生成确定性兜底文案，**不再发起不带 tools 的模型请求**，从源头消除 DSML 泄露。
3. 后端 `_strip_html()` 检测到 `<|DSML|...>` / `<｜...｜>` 等协议标记时截断并清洗；前端 `renderAssistantTextHtml()` 做同样的截断与兜底。
4. system prompt 增加规则：零结果必须停止调用；最终回答禁止输出 `DSML/tool_calls/invoke/parameter` 等内部标记。

> 原始 3 轮零命中复现证据留痕于 `logs/tool_audit.jsonl`（`2026-12-16 21:35:38–21:35:40`，`request_id=req-1797428137881-742369`，连续 3 次 `search_products` 均返回 `count=0`）。

**预算不足实测（独立会话）：**

- 22:10 初次复测 2/2 通过；22:13:55–22:13:57 与 22:16:22 追加独立复测 **4/4 通过**（均可在 `logs/tool_audit.jsonl` 查证，单次 `search_products` 返回 `count=0` 后即刻收尾）。

| 次数 | 工具 | 结果 | 回答 | DSML |
|---|---|---|---|---|
| 第 1 次 | `search_products`（1 次） | `count=0` | 目前没有符合这个条件的商品（颜色=蓝白、品类=水手服、预算≤100元）… | 无 |
| 第 2 次 | `search_products`（1 次） | `count=0` | 同上 | 无 |

两次均为 `mode=tool`、唯一 `done`、无 `<|DSML|>`、无 `parameter name=`。修复后 LIVE01–LIVE05 重新实测 5/5 通过。

## 修复后 8 类问题全量联调（与课堂汇报 PPT 第 8 页一致）

- 联调时间：2026-12-16 22:14:09–22:14:22（本地时间，对应审计记录见 `logs/tool_audit.jsonl`）
- 模型：`deepseek-flash`（独立会话、不强制工具）

| 序号 | 时间 | 用户问题 | 自主选定主工具与关键参数 | 观察到的结果 | 判定 |
|---|---|---|---|---|---|
| 01 | 22:14:09 | 腰围68cm，推荐什么尺码？ | `check_size` `{"waist_cm":68}` | 半身裙 M 码，说明 ±2cm 可调 | 通过 |
| 02 | 22:14:11 | JK008多少钱？介绍一下。 | `get_product_detail` `{"product_id":"JK008"}` | 樱花粉格纹百褶裙 · ¥119 | 通过 |
| 03 | 22:14:13 | 130元以内，推荐蓝白水手服。 | `search_products` `{"product_type":"水手服","color":"蓝白","price_max":130}` | 仅推荐 JK001 星野蓝白水手服 · ¥128 | 通过 |
| 04 | 22:14:17 | 100元以内，推荐蓝白水手服。 | `search_products` `{"price_max":100,"color":"蓝白","product_type":"水手服"}` | `count=0` → 单次调用即如实说明无符合商品，无 DSML | 通过 |
| 05 | 22:14:15 | 衣服有质量问题怎么处理？ | `search_knowledge` `{"query":"衣服有质量问题怎么处理 售后","top_k":3,"collections":["after_sales"]}` | `engine=chromadb`，命中售后知识 → 联系客服处理 | 通过 |
| 06 | 22:14:17 | JK001和JK008各一件，一共多少钱？ | `calc_total_price` `{"product_ids":["JK001","JK008"]}` | `128 + 119 = ¥247` | 通过 |
| 07 | 22:14:20 | 蓝白水手服有哪些？ | `search_products` `{"product_type":"水手服","color":"蓝白"}` | 真正蓝白仅 JK001；区分粉白 / 藏青 | 通过 |
| 08 | 22:14:22 | 黑色百褶裙有吗？ | `search_products` `{"product_type":"百褶裙","color":"黑色"}` | JK009 黑曜石黑色百褶裙 · ¥105 | 通过 |

离线回归（不消耗 API）：

```powershell
.venv\Scripts\python.exe -m unittest -v security_tests.model_regression
```

4 条用例全部通过：零命中不重试、轮数耗尽确定性收尾、直接 DSML 被拦截、协议标记变体清洗（含 `<||DSML||>`、`< | | DSML | |>`、`tool▁calls`、全角 `＜｜DSML｜＞`）。

## 备注

- LIVE04 额外调用了 `get_product_detail(JK008)` 作为上下文补充，不影响“必须出现 `search_knowledge` 成功结果”的判定；
- LIVE02/03/05 无 retrieval 事件，`engine` 列为“—”，不属于降级；
- 若在新机器无 Key，5 题应标记为“待验证”，可改用本地 BIZ01–BIZ07 演示（见 `docs/课堂演示指南.md`）。
