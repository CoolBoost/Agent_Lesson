"""一键执行全部安全用例并生成 report.md。

用法：
    python security_tests/run_all.py

退出码：
    0 全部通过；1 存在失败用例。
"""

from __future__ import annotations

import os
import sys
import time
import traceback
from collections import Counter

# 允许直接运行本脚本：把项目根目录加入 sys.path
_BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _BASE_DIR not in sys.path:
    sys.path.insert(0, _BASE_DIR)

# 与 app.py 一致：若当前 Python 的 sqlite 过低，自动切换到 .venv / Python 3.12，
# 保证 P03 能在真实 Chroma 环境下执行；通过环境变量防止无限重入。
from runtime import maybe_reexec  # noqa: E402

maybe_reexec(os.path.abspath(__file__))

# 启用测试钩子（_test_slow / _test_sleep / _test_internal_admin），
# 必须在导入 tools 之前设置，子进程沙箱也会继承该变量。
os.environ.setdefault("JK_ENABLE_TEST_TOOLS", "1")

from security_tests.cases import CASES  # noqa: E402
from security_tests.business_cases import BUSINESS_CASES  # noqa: E402
import tools  # noqa: E402


# 课程要求的必要工具集合：不写死总数，允许后续扩展
REQUIRED_TOOLS = {
    "search_products",
    "get_product_detail",
    "search_knowledge",
    "check_size",
}


def _registry_checks() -> list:
    """A0–A2：注册机制的三条不变量。

    A0 必要工具齐全（集合包含，而非数量等于）
    A1 名称唯一（重复注册必须抛错）
    A2 描述完整（长度 >= 30，且同时说明适用与不适用场景）
    """
    results = []

    # A0：必要工具全部存在
    missing = sorted(REQUIRED_TOOLS - set(tools.REGISTRY.keys()))
    results.append(
        (
            "A0",
            "注册表",
            "必要工具集合齐全",
            not missing,
            f"缺失={missing or '无'}；已注册={sorted(tools.REGISTRY.keys())}（下划线开头的为测试钩子，仅测试进程注册）",
        )
    )

    # A1：重复注册同名工具必须被拒绝
    duplicate_rejected = False
    duplicate_detail = ""
    try:
        tools.register(
            tools.ToolSpec(
                name="search_products",
                description="重复注册测试：适用于验证唯一性，不适用于真实调用。",
                parameters={"type": "object", "properties": {}},
                handler=lambda args: {},
            )
        )
        duplicate_detail = "重复注册竟然成功"
    except ValueError as exc:
        duplicate_rejected = True
        duplicate_detail = f"重复注册被拒绝：{exc}"
    results.append(("A1", "注册表", "工具名称唯一", duplicate_rejected, duplicate_detail))

    # A2：每个已注册工具的描述必须完整，确保模型能判断何时调用
    incomplete = []
    for spec in tools.all_specs():
        description = str(spec.description or "")
        if len(description) < 30 or "适用" not in description or "不适用" not in description:
            incomplete.append(spec.name)
    results.append(
        (
            "A2",
            "注册表",
            "工具描述包含适用/不适用",
            not incomplete,
            f"不完整={incomplete or '无'}（共 {len(tools.REGISTRY)} 个工具）",
        )
    )
    return results


def main() -> int:
    """执行用例、打印结果并写报告。"""
    print("=" * 70)
    print("樱町制服馆 · 工具调用安全用例")
    print("=" * 70)

    # 预热知识检索：BGE 首次加载可能超过 search_knowledge 的 8s 超时，
    # 预热后 P03 才能稳定在 chromadb 引擎下通过（不计入用例耗时）。
    try:
        from tools.knowledge_tools import warmup

        print("正在预热知识检索模型（首次可能较慢）...")
        warmup()
    except Exception as exc:
        print(f"预热跳过：{type(exc).__name__}: {exc}")

    results = []
    started = time.perf_counter()

    # 注册表检查放在最前面，避免后续用例注册测试工具影响检查结果
    for check_id, category, description, ok, detail in _registry_checks():
        results.append((check_id, category, description, ok, detail))
        print(f"[{'PASS' if ok else 'FAIL'}] {check_id} {description} — {detail}")

    # A3：用例编号唯一性（独立检查；通过时不计数，失败时写入报告）
    all_ids = ["A0", "A1", "A2"]
    all_ids += [case[0] for case in CASES]
    all_ids += [case[0] for case in BUSINESS_CASES]
    duplicates = [case_id for case_id, count in Counter(all_ids).items() if count > 1]
    if duplicates:
        detail = f"重复编号={sorted(duplicates)}"
        results.append(("A3", "注册表", "用例编号唯一", False, detail))
        print(f"[FAIL] A3 用例编号唯一 — {detail}")
    else:
        print(f"[PASS] A3 用例编号唯一 — 共 {len(all_ids)} 个编号均唯一")

    # 先跑机制/安全用例，再跑接口级业务回归（B 系列）
    for case_id, category, description, func in list(CASES) + list(BUSINESS_CASES):
        try:
            passed, detail = func()
        except Exception as exc:
            passed = False
            detail = f"用例执行异常：{type(exc).__name__}: {exc}"
            # 完整堆栈只打到控制台，报告里保留简短原因
            traceback.print_exc()
        results.append((case_id, category, description, bool(passed), str(detail)))
        print(f"[{'PASS' if passed else 'FAIL'}] {case_id} {description} — {detail}")

    elapsed = time.perf_counter() - started
    passed_count = sum(1 for item in results if item[3])
    total = len(results)

    # 生成 Markdown 报告，便于作为提交材料
    report_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "report.md")
    lines = [
        "# 工具调用安全用例报告",
        "",
        f"- 执行时间：{time.strftime('%Y-%m-%d %H:%M:%S')}",
        f"- 总耗时：{elapsed:.2f}s",
        f"- 结果：**{passed_count}/{total} 通过**",
        "",
        "| 编号 | 类别 | 用例 | 结果 | 详情 |",
        "|---|---|---|---|---|",
    ]
    for case_id, category, description, passed, detail in results:
        # 详情里的竖线会破坏 Markdown 表格，转义掉
        safe_detail = detail.replace("|", "\\|")
        lines.append(
            f"| {case_id} | {category} | {description} | "
            f"{'PASS' if passed else 'FAIL'} | {safe_detail} |"
        )
    lines.append("")
    with open(report_path, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines))

    print("-" * 70)
    print(f"结果：{passed_count}/{total} 通过，用时 {elapsed:.2f}s")
    print(f"报告：{report_path}")

    return 0 if passed_count == total else 1


if __name__ == "__main__":
    sys.exit(main())
