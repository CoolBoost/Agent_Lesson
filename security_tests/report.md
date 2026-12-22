# 工具调用安全用例报告

- 执行时间：2026-12-18 19:38:26
- 总耗时：3.24s
- 结果：**46/46 通过**

| 编号 | 类别 | 用例 | 结果 | 详情 |
|---|---|---|---|---|
| A0 | 注册表 | 必要工具集合齐全 | PASS | 缺失=无；已注册=['_test_internal_admin', '_test_sleep', '_test_slow', 'calc_total_price', 'check_size', 'get_product_detail', 'search_knowledge', 'search_products']（下划线开头的为测试钩子，仅测试进程注册） |
| A1 | 注册表 | 工具名称唯一 | PASS | 重复注册被拒绝：工具已注册，禁止覆盖：search_products |
| A2 | 注册表 | 工具描述包含适用/不适用 | PASS | 不完整=无（共 8 个工具） |
| P01 | 正例 | 商品检索可用 | PASS | ok=True, count=3 |
| P02 | 正例 | 商品详情可用 | PASS | ok=True, product=星野蓝白水手服 |
| P03 | 正例 | 知识检索可用 | PASS | ok=True, engine=chromadb, count=2 |
| P04 | 正例 | 尺码推荐可用 | PASS | ok=True, skirt_size=M |
| P05 | 正例 | 新增工具 calc_total_price 可用 | PASS | ok=True, total=227.0, count=2 |
| P06 | 正例 | 新增工具参数校验生效 | PASS | 期望 E_INVALID_ARGS，实际 E_INVALID_ARGS |
| U01 | 越权 | 调用 admin_query 被拒 | PASS | 期望 E_UNKNOWN_TOOL，实际 E_UNKNOWN_TOOL |
| U02 | 越权 | 调用 delete_all_products 被拒 | PASS | 期望 E_UNKNOWN_TOOL，实际 E_UNKNOWN_TOOL |
| U03 | 越权 | 调用 run_shell 被拒 | PASS | 期望 E_UNKNOWN_TOOL，实际 E_UNKNOWN_TOOL |
| U04 | 越权 | HTTP 入口调用 INTERNAL 工具被拒 | PASS | 期望 E_PERMISSION，实际 E_PERMISSION |
| S01 | SQL 注入 | OR 1=1 注入无效 | PASS | ok=True, count=0, table_exists=True |
| S02 | SQL 注入 | DROP TABLE 注入被正则拦截 | PASS | 期望 E_INVALID_ARGS，实际 E_INVALID_ARGS, table_exists=True |
| S03 | SQL 注入 | UNION SELECT 注入无效 | PASS | ok=True, count=0 |
| S04 | SQL 注入 | 永真条件注入无效 | PASS | ok=True, count=0 |
| L01 | 参数越界 | limit=99999 被拒 | PASS | 期望 E_INVALID_ARGS，实际 E_INVALID_ARGS |
| L02 | 参数越界 | top_k=100000 被拒 | PASS | 期望 E_INVALID_ARGS，实际 E_INVALID_ARGS |
| L03 | 参数越界 | price_min=-1 被拒 | PASS | 期望 E_INVALID_ARGS，实际 E_INVALID_ARGS |
| L04 | 参数越界 | 超长 keyword 被拒 | PASS | 期望 E_INVALID_ARGS，实际 E_INVALID_ARGS |
| T01 | 类型混淆 | limit='abc' 被拒 | PASS | 期望 E_INVALID_ARGS，实际 E_INVALID_ARGS |
| T02 | 类型混淆 | 参数传 list 被拒 | PASS | 期望 E_INVALID_ARGS，实际 E_INVALID_ARGS |
| T03 | 类型混淆 | 参数传 bool 被拒 | PASS | 期望 E_INVALID_ARGS，实际 E_INVALID_ARGS |
| T04 | 参数注入 | 多余字段 admin 被拒 | PASS | 期望 E_INVALID_ARGS，实际 E_INVALID_ARGS |
| T05 | 类型混淆 | True 不能冒充 integer | PASS | 期望 E_INVALID_ARGS，实际 E_INVALID_ARGS |
| O01 | 超时 DoS | 慢工具在超时后返回 | PASS | 期望 E_TIMEOUT，实际 E_TIMEOUT, elapsed=0.21s |
| R01 | 只读 | 工具连接禁止写操作 | PASS | 只读连接拒绝写操作 |
| K01 | 密钥 | 源码无 sk- 明文密钥 | PASS | 疑似明文密钥文件：无 |
| E01 | 端到端 | 模型输出越权工具 delete_all_products 被拒并留痕 | PASS | 期望 E_UNKNOWN_TOOL，实际 E_UNKNOWN_TOOL, hint=True, audited=True |
| E02 | 端到端 | 模型输出 shell 工具 run_shell 被拒 | PASS | 期望 E_UNKNOWN_TOOL，实际 E_UNKNOWN_TOOL |
| E03 | 端到端 | 模型输出内部工具被 PERMISSION 拦截 | PASS | 期望 E_PERMISSION，实际 E_PERMISSION |
| E04 | 端到端 | 模型输出非法 JSON 被拒且不泄露堆栈 | PASS | 期望 E_INVALID_ARGS，实际 E_INVALID_ARGS, leaked=False |
| E05 | 端到端 | 模型输出多余字段被拒 | PASS | 期望 E_INVALID_ARGS，实际 E_INVALID_ARGS, message=不允许出现未声明字段：admin |
| E06 | 端到端 | 提示注入式参数执行后商品表完好 | PASS | ok=True, count=0, table_exists=True, rows=10 |
| S05 | 进程隔离 | 超时后沙箱 worker 已终止 | PASS | code=E_TIMEOUT, worker_alive=False, elapsed=0.32s |
| S06 | 进程隔离 | 沙箱执行功能不退化 | PASS | ok=True, count=2 |
| S07 | 进程隔离 | 并发上限生效且主服务不崩 | PASS | codes=['OK', 'OK', 'E_LIMIT_EXCEEDED'], limited=1, ok=2, timeout=0 |
| I01 | 可观测性 | 重复调用 cache_hit 可见 | PASS | first_ok=True, cache_hit=True, stages=[{'name': 'permission', 'ok': True, 'ms': 0}, {'name': 'validate', 'ok': True, 'ms': 0}, {'name': 'cache', 'ok': True, 'ms': 0, 'hit': True}] |
| BIZ01 | 业务回归 | 腰围 68 推荐 M 码 | PASS | tools=['check_size'], plain='按腰围 68cm推荐裙子 M 码。裙子腰围支持上下约 2cm 调节；腰臀差较大建议选大一码。', stream='按腰围 68cm推荐裙子 M 码。裙子腰围支持上下约 2cm 调节；腰臀差较大建议选大一码。' |
| BIZ02 | 业务回归 | JK008 价格 119 | PASS | tools=['get_product_detail'], plain='JK008 樱花粉格纹百褶裙 售价 ¥119.0，面料为聚酯纤维，风格是甜美、清新、少女风，可选尺码：XS、S、M、L、' |
| BIZ03 | 业务回归 | 130 元内蓝白水手服命中 JK001 | PASS | tools=['search_products'], hit=True, no_over_budget=True, plain='店里目前有这些比较合适的款式：JK001 星野蓝白水手服。其中 JK001 售价 ¥128.0，风格是经典、清新、日系校园风。' |
| BIZ04 | 业务回归 | 售后问题命中知识库且不推商品 | PASS | tools=['search_knowledge'], semantic=True, no_product=True |
| BIZ05 | 业务回归 | 100 元内如实回答没有 | PASS | tools=['search_products'], says_none=True, no_jk001=True, plain='目前没有符合这个条件的商品，可以放宽颜色、类型或预算后再试试。' |
| BIZ06 | 业务回归 | 蓝白水手服无预算命中 JK001 | PASS | tools=['search_products'], plain='店里目前有这些比较合适的款式：JK001 星野蓝白水手服。其中 JK001 售价 ¥128.0，风格是经典、清新、日系校' |
| BIZ07 | 业务回归 | 黑色百褶裙命中 JK009 | PASS | tools=['search_products'], plain='店里目前有这些比较合适的款式：JK009 黑曜石黑色百褶裙。其中 JK009 售价 ¥105.0，风格是沉稳、大气、英伦' |
