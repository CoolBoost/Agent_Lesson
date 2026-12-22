"""工具统一执行入口。

完整链路（顺序不可调换）：
    注册表查找 → 权限校验 → 参数校验 → 参数清洗 → 幂等去重
    → 隔离执行（沙箱/进程内）→ 结果截断 → 审计 → 结构化回传

执行隔离策略：
    - 除 `search_knowledge` 外，全部工具在常驻子进程沙箱中执行；
      超时会真正终止 worker，下次调用自动重启。
    - `search_knowledge` 例外：BGE 模型加载成本高，子进程会重复加载，
      因此保留进程内执行，但仍受线程超时限制。
    - `TOOL_SANDBOX=0` 可回退到纯线程路径，便于排查兼容性问题。

返回结构：
    {"ok": True, "data": ..., "truncated": bool, "cache_hit": bool,
     "stages": [{"name","ok","ms","hit"?}]}
    {"ok": False, "error": {"code","message","hint"}, "cache_hit": False,
     "stages": [...], "timeout_kind"?: "sandbox_timeout"|"thread_timeout"}
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError
from dataclasses import dataclass, field
from typing import Any, Dict, Optional

from . import audit
from .errors import ToolError, ToolErrorCode, error_payload, ok_payload
from .registry import Permission, ToolSpec, get, all_specs
from .validator import validate

# 单个字符串参数清洗后的硬上限：即使 schema 没写 maxLength，也不允许无限长
_MAX_STRING_LEN = 200

# 知识检索在进程内执行（原因见模块文档）
_IN_PROCESS_TOOLS = {"search_knowledge"}


@dataclass
class ExecutionContext:
    """一次请求内的执行上下文。

    作用：
        - 携带 request_id 便于审计串联；
        - 缓存“同一工具 + 相同参数”的结果，实现请求内幂等，
          防止模型重复发起相同调用造成资源浪费。
    """

    # 请求标识，由 HTTP 层传入；缺失时执行器自行生成
    request_id: str = ""
    # 调用方身份，由服务端决定，HTTP 入口固定为 "chat"
    caller: str = "chat"
    # 幂等缓存：key 为 sha1(工具名 + 参数 JSON)
    cache: Dict[str, dict] = field(default_factory=dict)

    def new_request_id(self) -> str:
        """生成可读的请求 ID（时间戳 + 微秒），用于审计关联。"""
        return f"req-{int(time.time() * 1000)}-{int(time.perf_counter() * 1_000_000) % 1000000}"


def _hash_args(tool_name: str, args: dict) -> str:
    """计算工具名与参数的稳定摘要，作为幂等缓存键。"""
    try:
        raw = json.dumps(args, ensure_ascii=False, sort_keys=True, default=str)
    except Exception:
        raw = str(args)
    return hashlib.sha1(f"{tool_name}:{raw}".encode("utf-8")).hexdigest()


def _sanitize(value, depth: int = 0):
    """递归清洗参数。

    规则：
        - 字符串去首尾空白、剔除控制字符、硬截断到 200 字符；
        - 字典保持键不变，只清洗值（键来自 schema，无需改动）；
        - 列表逐项清洗；
        - 深度超过 6 层直接停止递归，避免构造恶意深层结构拖垮进程。
    """
    if depth > 6:
        return None
    if isinstance(value, str):
        # 去掉 \x00-\x1f 等控制字符，保留正常可见文本
        cleaned = "".join(ch for ch in value if ch >= " " or ch == "\n")
        cleaned = cleaned.strip()
        # 硬截断，作为 schema maxLength 之外的最后一道保险
        if len(cleaned) > _MAX_STRING_LEN:
            cleaned = cleaned[:_MAX_STRING_LEN]
        return cleaned
    if isinstance(value, dict):
        return {key: _sanitize(item, depth + 1) for key, item in value.items()}
    if isinstance(value, list):
        return [_sanitize(item, depth + 1) for item in value]
    # 数字、布尔、None 原样返回
    return value


def _truncate(spec: ToolSpec, data):
    """按 ToolSpec 的 max_items / max_chars 裁剪结果。

    返回 (裁剪后的数据, 是否发生裁剪)。
    """
    truncated = False
    # 列表结果直接按条数裁剪
    if isinstance(data, list) and len(data) > spec.max_items:
        data = data[: spec.max_items]
        truncated = True
    # 字典结果若含 items 列表（知识检索/商品检索的常见形态）也按条数裁剪
    if isinstance(data, dict):
        for key in ("items", "products", "results"):
            value = data.get(key)
            if isinstance(value, list) and len(value) > spec.max_items:
                data = dict(data)
                data[key] = value[: spec.max_items]
                truncated = True
    # 最后检查序列化长度，超出则退化为带说明的字符串预览
    try:
        text = json.dumps(data, ensure_ascii=False, default=str)
    except Exception:
        return str(data)[: spec.max_chars], True
    if len(text) > spec.max_chars:
        return (
            text[: spec.max_chars] + "…（结果过长已截断）",
            True,
        )
    return data, truncated


def _stage(stages: list, name: str, started: float, ok: bool = True, hit: bool = None) -> None:
    """追加一条阶段明细，ms 为相对该阶段起点的耗时。"""
    entry = {"name": name, "ok": bool(ok), "ms": int((time.perf_counter() - started) * 1000)}
    if hit is not None:
        entry["hit"] = bool(hit)
    stages.append(entry)


def _fail(
    context: ExecutionContext,
    spec_name: str,
    args_summary: str,
    started: float,
    code: ToolErrorCode,
    message: str,
    hint: str,
    stages: list,
    *,
    cache_hit: bool = False,
    timeout_kind: str = "",
    reason: str = "",
) -> dict:
    """构造失败回传，并统一写审计。"""
    audit.log(
        caller=context.caller,
        tool=spec_name,
        args_summary=args_summary,
        ok=False,
        status=code.value,
        duration_ms=int((time.perf_counter() - started) * 1000),
        reason=reason or message,
        request_id=context.request_id,
        cache_hit=cache_hit,
        result_summary=message[:80],
        timeout_kind=timeout_kind,
    )
    payload = error_payload(code, message, hint)
    payload["cache_hit"] = bool(cache_hit)
    payload["stages"] = stages
    if timeout_kind:
        payload["timeout_kind"] = timeout_kind
    return payload


def _run_in_thread(spec: ToolSpec, args: dict) -> dict:
    """线程内执行（知识工具或 TOOL_SANDBOX=0 回退路径）。"""
    pool = ThreadPoolExecutor(max_workers=1)
    try:
        future = pool.submit(spec.handler, args)
        try:
            return {"status": "ok", "data": future.result(timeout=spec.timeout_s)}
        except FutureTimeoutError:
            return {"status": "timeout", "timeout_kind": "thread_timeout"}
        except ToolError as exc:
            return {
                "status": "error",
                "code": exc.code.value,
                "message": exc.message,
                "hint": exc.hint,
                "reason": exc.message,
            }
        except Exception as exc:
            return {
                "status": "error",
                "code": ToolErrorCode.INTERNAL.value,
                "message": f"工具 {spec.name} 执行失败",
                "hint": "请稍后重试；若持续失败请联系管理员",
                "reason": f"{type(exc).__name__}: {exc}",
            }
    finally:
        # 超时场景不阻塞等待，交由解释器回收线程
        pool.shutdown(wait=False)


def _run_in_sandbox(spec: ToolSpec, args: dict) -> dict:
    """沙箱执行；任何启动失败都收敛为结构化错误。"""
    try:
        # 延迟导入，避免 tools 包初始化时创建子进程
        from .sandbox import SANDBOX

        response = SANDBOX.call(spec.name, args, spec.timeout_s)
    except Exception as exc:
        return {
            "status": "error",
            "code": ToolErrorCode.INTERNAL.value,
            "message": "工具沙箱不可用",
            "hint": "请检查运行环境后重试",
            "reason": f"{type(exc).__name__}: {exc}",
        }

    status = response.get("status")
    if status == "ok":
        return response
    if status == "timeout":
        return {"status": "timeout", "timeout_kind": "sandbox_timeout"}
    if status == "limited":
        return {
            "status": "limited",
            "code": ToolErrorCode.LIMIT_EXCEEDED.value,
            "message": response.get("message", "工具并发已达上限"),
            "hint": "请稍后重试",
        }
    return {
        "status": "error",
        "code": response.get("code", ToolErrorCode.INTERNAL.value),
        "message": response.get("message", f"工具 {spec.name} 执行失败"),
        "hint": response.get("hint", "请稍后重试"),
        "reason": response.get("detail", response.get("message", "")),
    }


def _call_handler(spec: ToolSpec, args: dict) -> dict:
    """按工具类型选择执行位置。"""
    # 知识检索例外：进程内执行，避免重复加载 BGE
    if spec.name in _IN_PROCESS_TOOLS:
        return _run_in_thread(spec, args)
    # 环境变量回退开关：TOOL_SANDBOX=0 时全部走线程路径
    if os.environ.get("TOOL_SANDBOX", "1") == "0":
        return _run_in_thread(spec, args)
    return _run_in_sandbox(spec, args)


def execute(
    tool_name: str,
    raw_args: Any,
    *,
    caller: str = "chat",
    context: Optional[ExecutionContext] = None,
    request_id: str = "",
) -> dict:
    """执行一个已注册工具，并返回统一结构。

    参数：
        tool_name: 模型给出的工具名
        raw_args:  模型给出的参数（应为 dict）
        caller:    调用方身份，HTTP 聊天入口固定 "chat"
        context:   可选执行上下文；不传则本次调用内部新建
        request_id: 可选请求 ID；context 已有时以 context 为准
    """
    # 计时从最外层开始，审计中的 duration 覆盖全链路
    started = time.perf_counter()
    # 未传上下文时创建一个；这样单独调用 execute 也能工作
    if context is None:
        context = ExecutionContext(request_id=request_id or f"req-{int(time.time() * 1000)}")
    # 调用方以显式参数为准，防止复用一个 caller=internal 的上下文造成越权
    context.caller = caller or context.caller
    if request_id and not context.request_id:
        context.request_id = request_id

    # 参数摘要先算出来，后续所有失败路径都能审计
    args_summary = audit.summarize(raw_args, limit=200)

    # 阶段明细：permission / validate / cache / execute
    stages: list = []

    # ---------- ① 注册表查找 ----------
    spec = get(tool_name)
    if spec is None:
        allowed = ", ".join(spec_item.name for spec_item in all_specs()) or "（无）"
        return _fail(
            context,
            str(tool_name),
            args_summary,
            started,
            ToolErrorCode.UNKNOWN_TOOL,
            f"工具 {tool_name} 不存在或不允许调用",
            f"可用工具：{allowed}",
            stages,
            reason="工具未注册",
        )

    # ---------- ② 权限校验 ----------
    # INTERNAL 工具只允许服务端内部调用者；HTTP 入口由服务端写死 caller="chat"，
    # 请求体无法影响该值，因此无法伪造内部身份。
    stage_start = time.perf_counter()
    if spec.permission == Permission.INTERNAL and caller != "internal":
        _stage(stages, "permission", stage_start, ok=False)
        return _fail(
            context,
            spec.name,
            args_summary,
            started,
            ToolErrorCode.PERMISSION,
            f"当前会话无权调用内部工具 {spec.name}",
            "该工具仅供服务端内部任务使用，请改用公开的只读工具",
            stages,
            reason="调用方无内部权限",
        )
    _stage(stages, "permission", stage_start, ok=True)

    # ---------- ③ 参数校验 ----------
    stage_start = time.perf_counter()
    # 布尔值、列表、None 都不是合法的参数容器，直接拒绝
    if not isinstance(raw_args, dict):
        _stage(stages, "validate", stage_start, ok=False)
        return _fail(
            context,
            spec.name,
            args_summary,
            started,
            ToolErrorCode.INVALID_ARGS,
            "工具参数必须是一个 JSON 对象",
            "请按工具声明的 parameters 传参，例如 {\"limit\": 3}",
            stages,
            reason="参数不是对象",
        )
    passed, message = validate(raw_args, spec.parameters)
    if not passed:
        _stage(stages, "validate", stage_start, ok=False)
        return _fail(
            context,
            spec.name,
            args_summary,
            started,
            ToolErrorCode.INVALID_ARGS,
            message,
            "请修正参数后重试；不要添加声明之外的字段",
            stages,
            reason=message,
        )
    _stage(stages, "validate", stage_start, ok=True)

    # ---------- ④ 参数清洗 ----------
    # 校验通过后再清洗，避免清洗改变长度导致误判 schema；清洗只做额外收敛
    args = _sanitize(raw_args)

    # ---------- ⑤ 幂等去重 ----------
    stage_start = time.perf_counter()
    cache_key = _hash_args(spec.name, args)
    if spec.idempotent and cache_key in context.cache:
        cached = context.cache[cache_key]
        _stage(stages, "cache", stage_start, ok=True, hit=True)
        # 深拷贝，防止调用方修改缓存对象污染后续结果
        result = copy.deepcopy(cached)
        result["cache_hit"] = True
        result["stages"] = stages
        audit.log(
            caller=context.caller,
            tool=spec.name,
            args_summary=args_summary,
            ok=bool(result.get("ok")),
            status="CACHE_HIT",
            duration_ms=int((time.perf_counter() - started) * 1000),
            reason="请求内重复调用，复用结果",
            request_id=context.request_id,
            cache_hit=True,
            result_summary=audit.summarize(result.get("data"), limit=80),
        )
        return result
    _stage(stages, "cache", stage_start, ok=True, hit=False)

    # ---------- ⑥ 隔离执行 ----------
    stage_start = time.perf_counter()
    response = _call_handler(spec, args)
    status = response.get("status")

    if status != "ok":
        _stage(stages, "execute", stage_start, ok=False)
        if status == "timeout":
            timeout_kind = response.get("timeout_kind", "sandbox_timeout")
            return _fail(
                context,
                spec.name,
                args_summary,
                started,
                ToolErrorCode.TIMEOUT,
                f"工具 {spec.name} 执行超时（>{spec.timeout_s}s）",
                "请缩小查询范围或稍后重试",
                stages,
                timeout_kind=timeout_kind,
                reason=f"{timeout_kind}: 超过 {spec.timeout_s}s 未完成",
            )
        if status == "limited":
            return _fail(
                context,
                spec.name,
                args_summary,
                started,
                ToolErrorCode.LIMIT_EXCEEDED,
                response.get("message", "工具并发已达上限"),
                response.get("hint", "请稍后重试"),
                stages,
                reason="并发上限",
            )
        # 工具主动抛错或 worker 异常
        try:
            code = ToolErrorCode(response.get("code", ToolErrorCode.INTERNAL.value))
        except ValueError:
            code = ToolErrorCode.INTERNAL
        return _fail(
            context,
            spec.name,
            args_summary,
            started,
            code,
            response.get("message", f"工具 {spec.name} 执行失败"),
            response.get("hint", "请稍后重试"),
            stages,
            reason=response.get("reason", response.get("message", "")),
        )

    data = response.get("data")
    _stage(stages, "execute", stage_start, ok=True)

    # ---------- ⑦ 结果截断 ----------
    data, truncated = _truncate(spec, data)

    # ---------- ⑧ 审计（成功路径） ----------
    duration_ms = int((time.perf_counter() - started) * 1000)
    audit.log(
        caller=context.caller,
        tool=spec.name,
        args_summary=args_summary,
        ok=True,
        status="OK",
        duration_ms=duration_ms,
        reason="结果已截断" if truncated else "",
        request_id=context.request_id,
        cache_hit=False,
        result_summary=audit.summarize(data, limit=80),
    )

    # ---------- ⑨ 结构化回传 ----------
    result = ok_payload(data, truncated=truncated)
    result["cache_hit"] = False
    result["stages"] = stages
    # 幂等工具写入请求级缓存，供同请求后续重复调用复用
    if spec.idempotent:
        context.cache[cache_key] = copy.deepcopy(result)
    return result
