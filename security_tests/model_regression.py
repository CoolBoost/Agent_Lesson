"""真实模型工具循环的离线回归用例（不消耗 API 额度）。

现有 46 条安全/业务用例主要覆盖工具执行器和无 Key 本地路由；
这里的 4 条用例用假的 OpenAI 响应直接驱动 app._tool_stage，
覆盖真实联调中暴露的两个问题：

1. search_products 合法零命中后，模型反复放宽条件搜索，耗尽轮数；
2. 模型把 DeepSeek 内部 DSML 工具协议当正文输出。

运行：
    .venv\\Scripts\\python.exe -X utf8 security_tests\\model_regression.py
"""

from __future__ import annotations

import os
import sys
import unittest
from types import SimpleNamespace

_BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _BASE_DIR not in sys.path:
    sys.path.insert(0, _BASE_DIR)

import app as backend
import tools


def _tool_call(name: str, arguments: str, call_id: str = "call-1"):
    """构造与 OpenAI SDK 结构一致的伪造 tool_call 对象。"""
    return SimpleNamespace(
        id=call_id,
        function=SimpleNamespace(name=name, arguments=arguments),
    )


class _Client:
    """最小 OpenAI client 鸭子类型，只实现 chat.completions.create。"""

    def __init__(self, responses):
        """接收预设响应队列并记录每次模型请求参数。"""
        self.responses = list(responses)
        self.calls = []
        self.chat = SimpleNamespace(
            completions=SimpleNamespace(create=self._create)
        )

    def _create(self, **kwargs):
        """按顺序弹出一条预设响应；若多发请求则直接断言失败。"""
        self.calls.append(kwargs)
        if not self.responses:
            raise AssertionError("模型循环发起了多余的请求")
        return self.responses.pop(0)


def _response(content="", tool_calls=None):
    """构造单条 OpenAI chat.completions 响应对象。"""
    message = SimpleNamespace(
        content=content,
        tool_calls=tool_calls,
        reasoning_content=None,
    )
    return SimpleNamespace(choices=[SimpleNamespace(message=message)])


class ModelLoopRegression(unittest.TestCase):
    """验证零命中早停、轮数耗尽兜底与 DSML 协议清洗的离线回归测试集。"""

    def setUp(self):
        """保存原模型客户端并初始化每条用例的事件列表与执行上下文。"""
        self._old_client = backend.client
        self.events = []
        self.context = tools.ExecutionContext(caller="chat", request_id="regression")

    def tearDown(self):
        """恢复全局 backend.client，避免测试间状态污染。"""
        backend.client = self._old_client

    def _run(self, responses, force_tool=False):
        """注入伪造客户端并执行一轮 backend._tool_stage，返回客户端、答案与工具标志。"""
        fake = _Client(responses)
        backend.client = fake
        self.events = []
        answer, used_tools = backend._tool_stage(
            [], lambda event, payload: self.events.append((event, payload)),
            self.context, force_tool,
        )
        return fake, answer, used_tools

    def test_zero_result_returns_immediately_without_retry(self):
        """合法空结果必须立即收尾：只调用一次检索，不再请求模型。"""
        args = '{"product_type":"水手服","color":"蓝白","price_max":100,"limit":10}'
        fake, answer, used_tools = self._run(
            [_response(tool_calls=[_tool_call("search_products", args)])]
        )
        self.assertTrue(used_tools)
        self.assertEqual(len(fake.calls), 1, "零命中后不应再次请求模型")
        self.assertIn("没有符合", answer)
        self.assertIn("预算≤100", answer)
        self.assertNotIn("JK001", answer)
        self.assertNotIn("DSML", answer)
        self.assertNotIn("search_products", answer)
        names = [name for name, _ in self.events]
        self.assertEqual(names.count("tool_call"), 1)
        self.assertEqual(names.count("tool_result"), 1)
        result = next(payload for name, payload in self.events if name == "tool_result")
        self.assertTrue(result["ok"])
        retrieval = next(payload for name, payload in self.events if name == "retrieval")
        self.assertEqual(retrieval["product_count"], 0)
        self.assertEqual(retrieval["items"], [])

    def test_tool_round_exhaustion_has_deterministic_fallback(self):
        """非空结果也不能无限循环；第 3 轮后直接用最后结果收尾。"""
        args = '{"color":"蓝","limit":1}'
        responses = [
            _response(tool_calls=[_tool_call("search_products", args, f"call-{i}")])
            for i in range(3)
        ]
        fake, answer, used_tools = self._run(responses)
        self.assertTrue(used_tools)
        self.assertEqual(len(fake.calls), 3)
        self.assertTrue(all(call.get("tools") for call in fake.calls),
                        "每一轮都应携带 tools，不能发起无 tools 的收尾请求")
        self.assertIn("JK001", answer)
        self.assertNotIn("DSML", answer)

    def test_dsml_in_direct_model_content_is_blocked(self):
        """模型把工具协议当最终正文返回时，不得到达前端。"""
        raw = (
            "好的<||DSML|| calls><||DSML|| invoke name=\"search_products\">"
            "<||DSML|| parameter name=\"price_max\">100"
        )
        fake, answer, used_tools = self._run([_response(content=raw)])
        self.assertFalse(used_tools)
        self.assertEqual(len(fake.calls), 1)
        self.assertNotIn("DSML", answer)
        self.assertNotIn("search_products", answer)
        self.assertNotIn("100", answer)
        self.assertIn("没有返回可用结果", answer)

    def test_protocol_filter_variants_and_normal_html(self):
        """后端清洗覆盖协议标记变体，同时保留正常内容与普通 HTML 文本。"""
        variants = [
            "<|DSML| calls><|DSML| invoke>",
            "<||DSML|| calls>",
            "< | | DSML | | calls>",
            "<｜tool▁calls▁begin｜>{\"name\":\"x\"}",
            "＜ ｜ DSML ｜ calls＞",
        ]
        for raw in variants:
            with self.subTest(raw=raw):
                self.assertEqual(backend._strip_html(raw), "")
                self.assertEqual(backend._strip_html("正常回答" + raw + "内部内容"), "正常回答")
        self.assertEqual(
            backend._strip_html('星野蓝白水手服 <span style="color:blue">JK001</span>'),
            "星野蓝白水手服 JK001",
        )
        zero = tools.execute(
            "search_products", {"product_type": "水手服", "color": "蓝白", "price_max": 100},
            caller="chat", context=tools.ExecutionContext(caller="chat", request_id="regression-hint"),
        )
        self.assertTrue(zero["ok"])
        self.assertEqual(zero["data"]["count"], 0)
        self.assertIn("立即停止调用工具", zero["data"]["hint"])
        self.assertIn("禁止自行放宽", zero["data"]["hint"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
