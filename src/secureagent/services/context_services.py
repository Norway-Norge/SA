"""Context measurement and compaction services used by the pressure plugin."""

import json
import os
from threading import RLock
from typing import Literal, Protocol

from cordis_py import Service
from secureagent.agent.context import ContextCompactionError


class CompactionProvider(Protocol):
    """A single runtime-selected implementation, not a per-call provider ID."""

    def compact_if_needed(self, handler, trigger: Literal["pressure", "context-overflow"], messages, tools) -> bool: ...
    def compact_now(self, handler) -> bool: ...


class TokenMeterService(Service):
    def __init__(self, ctx):
        super().__init__(ctx, "tokenMeter")

    def estimate(self, messages, tools):
        wire = json.dumps({"messages": messages, "tools": tools}, ensure_ascii=False, separators=(",", ":"))
        return max((len(wire) + 3) // 4, (len(wire.encode("utf-8")) + 2) // 3)

    def context_window(self):
        value = os.environ.get("SA_CONTEXT_WINDOW", "")
        return int(value) if value.isascii() and value.isdecimal() and len(value) <= 9 and int(value) > 0 else None


class CompactionService(Service):
    def __init__(self, ctx):
        self._lock = RLock()
        self._entry = None
        super().__init__(ctx, "compaction")

    def register_provider(self, provider: CompactionProvider):
        if not callable(getattr(provider, "compact_if_needed", None)) or not callable(getattr(provider, "compact_now", None)):
            raise ValueError("压缩 provider 无效")
        entry = (object(), provider)
        with self._lock:
            if self._entry is not None:
                raise ValueError("压缩 provider 已注册")
            self._entry = entry
        def dispose():
            with self._lock:
                if self._entry is entry:
                    self._entry = None
        return dispose

    def _provider(self):
        with self._lock:
            return self._entry[1] if self._entry else None

    def compact_if_needed(self, handler, trigger, messages, tools):
        if trigger not in {"pressure", "context-overflow"}:
            raise ValueError("无效的上下文压缩触发类型")
        provider = self._provider()
        if provider is None:
            return False
        result = provider.compact_if_needed(handler, trigger, messages, tools)
        if type(result) is not bool:
            raise ContextCompactionError("压缩 provider 不可用或返回无效结果。")
        return result

    def compact_now(self, handler):
        provider = self._provider()
        if provider is None:
            raise ContextCompactionError("压缩 provider 未启用。")
        result = provider.compact_now(handler)
        if type(result) is not bool:
            raise ContextCompactionError("压缩 provider 不可用或返回无效结果。")
        return result
