"""Bind declared PowerShell escalation retries to a prior denied call."""

import hashlib
import hmac
import threading
import time
from dataclasses import dataclass

from secureagent.security.pre_execute import DecisionKind, PreExecuteDecision


@dataclass(frozen=True)
class DeniedCall:
    digest: bytes
    workspace: str
    mode: str
    expires: float


class RetryRecords:
    """Ephemeral, bounded records; command text and hashes never leave the process."""

    def __init__(self, *, ttl=600, maximum=256, clock=time.monotonic):
        self._ttl, self._maximum, self._clock = ttl, maximum, clock
        self._lock = threading.RLock()
        self._records = {}

    @staticmethod
    def _digest(command):
        return hashlib.sha256(command.encode("utf-8")).digest()

    def remember(self, call):
        if not call.session_id or not call.tool_call_id or len(call.tool_call_id) > 256:
            return False
        command = call.arguments.get("command")
        if not isinstance(command, str):
            return False
        now = self._clock()
        key = (call.session_id, call.tool_call_id)
        with self._lock:
            self._records = {k: v for k, v in self._records.items() if v.expires > now}
            if key in self._records or len(self._records) >= self._maximum:
                return False
            self._records[key] = DeniedCall(self._digest(command), call.workspace, call.permission_mode, now + self._ttl)
        return True

    def check(self, call, *, consume=False):
        retry_of = call.arguments.get("retry_of")
        if retry_of is None:
            return None
        command = call.arguments.get("command")
        target = call.arguments.get("sandbox_permissions")
        wider = {"read-only": {"workspace-write", "danger-full-access"},
                 "workspace-write": {"danger-full-access"}}
        if (not isinstance(retry_of, str) or not retry_of.strip() or len(retry_of) > 256
                or not call.session_id or not isinstance(command, str)
                or target not in wider.get(call.permission_mode, set())):
            return "重试必须引用本会话被拒绝的调用并申请更宽权限"
        key = (call.session_id, retry_of)
        with self._lock:
            item = self._records.get(key)
            if item is None or item.expires <= self._clock():
                self._records.pop(key, None)
                return "原调用不存在、已使用或已过期，请重新检查实际状态"
            if (item.workspace != call.workspace or item.mode != call.permission_mode
                    or not hmac.compare_digest(item.digest, self._digest(command))):
                return "重试命令或执行上下文与原调用不一致"
            if consume:
                del self._records[key]
        return None

    def clear(self):
        with self._lock:
            self._records.clear()


def install(scope, ctx):
    records = RetryRecords()

    async def before(call, next_):
        reason = records.check(call) if call.name == "pwsh" else None
        return PreExecuteDecision(DecisionKind.DENY, reason) if reason else await next_()

    def guard(call):
        return records.check(call, consume=True) if call.name == "pwsh" else None

    async def execute(call, next_):
        result = await next_()
        if call.name != "pwsh" or call.arguments.get("retry_of") is not None:
            return result
        sandbox = result.get("sandbox") if isinstance(result, dict) else None
        if (isinstance(sandbox, dict) and sandbox.get("denied") is True
                and call.permission_mode in {"read-only", "workspace-write"}
                and result.get("status") == "COMPLETED" and not result.get("truncated")
                and records.remember(call)):
            result = dict(result)
            result["retry_of"] = call.tool_call_id
            result["retry_notice"] = "可能的权限拒绝仅依据输出判断；命令可能已有副作用，检查实际状态后再决定是否申请重试。"
        return result

    ctx.on("tools/pre-execute", before)
    ctx.on("tools/execute", execute)
    scope.register_guard(guard)
    scope.register_cleanup(records.clear)
