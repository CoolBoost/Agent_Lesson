"""工具层统一错误定义。

设计原因：
    工具执行体、校验器与执行器需要一套共享的错误码，才能让模型侧稳定地
    区分“参数写错了”“没有权限”“工具不存在”等情况，并据此自我纠正。
    同时，所有错误都收敛为可直接展示的中文文案，绝不把 Python 堆栈
    泄露给模型或前端。
"""

from __future__ import annotations

# 标准库枚举：用字符串枚举保证 JSON 序列化后仍然是可读字符串
from enum import Enum


class ToolErrorCode(str, Enum):
    """工具调用可能返回的错误码。

    继承 str 让它在 json.dumps 时天然可用，无需额外转换。
    """

    # 参数缺失、类型错误、越界、含未声明字段等校验失败
    INVALID_ARGS = "E_INVALID_ARGS"
    # 当前调用方无权调用该工具（越权拦截）
    PERMISSION = "E_PERMISSION"
    # 工具名未在注册表中登记（同时也是未知/越权工具的拦截点）
    UNKNOWN_TOOL = "E_UNKNOWN_TOOL"
    # 执行超过 ToolSpec.timeout_s 规定的时限
    TIMEOUT = "E_TIMEOUT"
    # 目标资源不存在，例如查询了不存在的商品编号
    NOT_FOUND = "E_NOT_FOUND"
    # 结果条数或长度超过声明上限
    LIMIT_EXCEEDED = "E_LIMIT_EXCEEDED"
    # 执行体内部异常，对外只给泛化文案，堆栈仅进审计日志
    INTERNAL = "E_INTERNAL"


class ToolError(Exception):
    """执行体内主动抛出的结构化错误。

    工具实现里遇到“可预期”的失败（找不到商品、知识库不可用）时抛它，
    由执行器统一转成 {ok:false, error:{...}}，避免每个工具各写一套返回格式。
    """

    def __init__(self, code: ToolErrorCode, message: str, hint: str = "") -> None:
        """初始化结构化工具异常（错误码、可读提示与纠错建议）。"""
        # 保存错误码，执行器据此决定 HTTP/SSE 中的错误标识
        self.code = code
        # 面向用户与模型的中文可读说明
        self.message = message
        # 告诉模型“下一步怎么改”，用于自我纠错
        self.hint = hint
        # 同时初始化基类，保证 str(exc) 有内容可打印
        super().__init__(message)

    def to_dict(self) -> dict:
        """转成统一错误结构，供执行器与审计复用。"""
        return {
            "code": self.code.value,
            "message": self.message,
            "hint": self.hint,
        }


def error_payload(code: ToolErrorCode, message: str, hint: str = "") -> dict:
    """构造统一的失败回传结构。

    返回值严格遵循 {ok:false, error:{code,message,hint}}，
    让模型侧永远拿到可读错误而非异常对象。
    """
    return {
        "ok": False,
        "error": {
            "code": code.value,
            "message": message,
            "hint": hint,
        },
    }


def ok_payload(data, truncated: bool = False) -> dict:
    """构造统一的成功回传结构。

    truncated 用于告知调用方：结果因条数/长度上限被裁剪过，
    模型可据此决定是否缩小查询范围再试一次。
    """
    return {
        "ok": True,
        "data": data,
        "truncated": bool(truncated),
    }
