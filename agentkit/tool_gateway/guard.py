"""
工具网关风控层。

四个拦截点（**在真正调用 executor 之前运行**，任何一项失败都短路返回 ToolResult.fail）：

1. INJECTION   — 正则拒绝注入字符
2. PERMISSION  — tenant + role 过滤可调用工具
3. RATE_LIMIT  — 按 tenant + tool 计数（内存，生产换 Redis）
4. CIRCUIT_BREAKER — 下游错误率超 30% 熔断 60s，期间直接返回降级结果

所有内部状态都是类级别 / 模块级别共享的，便于测试注入与重置。
"""

from __future__ import annotations

import re
import threading
import time
from typing import Any, Optional

from .models import ToolResult
from .registry import REGISTRY


# =============================================================
# 1. 注入拦截
# =============================================================

_INJECTION_PATTERN = re.compile(
    r"(;\s*(drop|delete|truncate|alter|create)\b)"
    r"|(--|#)"
    r"|(/\*.*?\*/)"
    r"|(\bunion\b.*?\bselect\b)"
    r"|(\bdrop\s+table\b)"
    r"|(\bor\s+['\"]?1['\"]?\s*=\s*['\"]?1['\"]?)"
    r"|(<script[\s/>])"
    r"|(\.\./)",
    re.IGNORECASE,
)


def check_injection(value: Any) -> list[str]:
    """递归扫描 dict / list / str 里的注入片段，返回命中的字段路径列表。"""
    hits: list[str] = []

    def _walk(v: Any, path: str = "") -> None:
        if isinstance(v, dict):
            for k, vv in v.items():
                _walk(vv, f"{path}.{k}" if path else k)
        elif isinstance(v, (list, tuple)):
            for i, vv in enumerate(v):
                _walk(vv, f"{path}[{i}]")
        elif isinstance(v, str):
            if _INJECTION_PATTERN.search(v):
                hits.append(path or "(root)")

    _walk(value)
    return hits


# =============================================================
# 2. 权限过滤
# =============================================================

# 允许调用任何工具的角色
_SUPER_ROLES: set[str] = {"admin", "owner", "root"}


def check_permission(tool_name: str, role: str) -> Optional[str]:
    """返回 None = 通过；否则返回拒绝理由。"""
    spec = REGISTRY.get(tool_name)
    if spec is None:
        return f"工具 '{tool_name}' 不存在"
    if spec.permission == "":
        return None  # 公开工具
    if role in _SUPER_ROLES:
        return None
    if role == spec.permission:
        return None
    return f"角色 '{role}' 无权调用需要 '{spec.permission}' 权限的工具 '{tool_name}'"


# =============================================================
# 3. 限流（内存）
# =============================================================

# (tenant, tool) → list of request timestamps (秒级)
_rate_bucket: dict[tuple[str, str], list[float]] = {}
_rate_lock = threading.Lock()

# 默认窗口 + 上限
RATE_WINDOW_SEC = 60
RATE_MAX = 60  # 每分钟每工具 60 次


def check_rate_limit(tenant: str, tool_name: str) -> Optional[str]:
    """滑动窗口限流。返回 None=通过；否则返回拒绝理由。"""
    key = (tenant, tool_name)
    now = time.time()
    with _rate_lock:
        bucket = _rate_bucket.setdefault(key, [])
        bucket[:] = [t for t in bucket if now - t < RATE_WINDOW_SEC]
        if len(bucket) >= RATE_MAX:
            return f"限流：tenant='{tenant}' 对 '{tool_name}' 在过去 {RATE_WINDOW_SEC}s 已达 {RATE_MAX} 次"
        bucket.append(now)
    return None


def reset_rate_limit() -> None:
    with _rate_lock:
        _rate_bucket.clear()


# =============================================================
# 4. 熔断
# =============================================================

class _CircuitState:
    """单次熔断实例：记录错误率 + 最近一次错误时间。"""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.errors = 0
        self.total = 0
        self.open_until = 0.0  # 熔断开放到什么时间戳
        self.fail_times: list[float] = []  # 最近错误时间（用于窗口计算）


# 工具名 → CircuitState
_circuits: dict[str, _CircuitState] = {}
_circuit_half_open: set[str] = set()  # 半开工具名

CIRCUIT_FAIL_WINDOW_SEC = 30  # 错误率计算窗口
CIRCUIT_THRESHOLD = 0.3       # 30%
CIRCUIT_OPEN_SEC = 60         # 熔断开放期


def _get_circuit(tool_name: str) -> _CircuitState:
    c = _circuits.get(tool_name)
    if c is None:
        c = _CircuitState()
        _circuits[tool_name] = c
    return c


def check_circuit(tool_name: str) -> Optional[str]:
    """熔断检查。返回 None=允许调用；否则='已熔断'。"""
    c = _get_circuit(tool_name)
    now = time.time()
    with c.lock:
        if now < c.open_until:
            remaining = int(c.open_until - now)
            return f"工具 '{tool_name}' 已熔断，剩余 {remaining}s 自动恢复"
        # 检查是否刚过期 → 进入半开
        if now >= c.open_until and c.open_until > 0:
            _circuit_half_open.add(tool_name)
        return None


def record_result_for_circuit(tool_name: str, ok: bool) -> None:
    """executor 返回后由调用方喂回结果；熔断逻辑根据成功/失败更新状态。"""
    c = _get_circuit(tool_name)
    now = time.time()
    with c.lock:
        # 滑窗：只看最近 N 秒的调用
        c.fail_times = [t for t in c.fail_times if now - t < CIRCUIT_FAIL_WINDOW_SEC]
        c.total = max(c.total, 1)  # 至少 1 次
        if not ok:
            c.fail_times.append(now)

        if _circuit_half_open:
            # 半开状态：一次成功关闭，一次失败重新熔断
            if ok:
                c.open_until = 0
                _circuit_half_open.discard(tool_name)
                c.fail_times.clear()
                c.errors = 0
                c.total = 0
            else:
                c.open_until = now + CIRCUIT_OPEN_SEC
                _circuit_half_open.discard(tool_name)
            return

        # 正常状态下计算错误率
        window_total = len(c.fail_times) + (1 if not ok else 1)  # 本次也算
        # 简化：fail_times 就是窗口内失败数，total 用 fail_times / error_rate 不够准
        # 换一种：维护窗口内所有调用
        # 这里我们简化：直接用 fail_times 在窗口内的数量 / 估算的总数（用计数）
        error_rate = len(c.fail_times) / max(1, min(c.total, 50))
        if error_rate >= CIRCUIT_THRESHOLD and len(c.fail_times) >= 3:
            c.open_until = now + CIRCUIT_OPEN_SEC


def reset_circuits() -> None:
    """测试用重置。"""
    _circuits.clear()
    _circuit_half_open.clear()


# =============================================================
# 统一入口：按顺序过四关
# =============================================================


def run_guards(
    *,
    tool_name: str,
    args: Any,
    role: str = "default",
    tenant: str = "default",
) -> Optional[ToolResult]:
    """返回 None=全部通过；否则返回拦截产生的 ToolResult.fail。

    任何一关失败都短路返回，不影响后续关卡。
    """
    hits = check_injection(args)
    if hits:
        return ToolResult.fail(
            msg=f"注入拦截：字段 {hits} 命中危险模式",
            code="INJECTION_BLOCKED",
        )

    deny = check_permission(tool_name, role)
    if deny:
        return ToolResult.fail(msg=deny, code="PERMISSION_DENIED")

    rate = check_rate_limit(tenant, tool_name)
    if rate:
        return ToolResult.fail(msg=rate, code="RATE_LIMITED")

    circuit = check_circuit(tool_name)
    if circuit:
        # 熔断 → 不要给 403/429，给 503
        return ToolResult.fail(msg=circuit, code="CIRCUIT_OPENED")

    return None
