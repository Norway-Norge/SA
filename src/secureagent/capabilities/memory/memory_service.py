"""Shared interface for the currently installed user-memory provider."""
from threading import RLock
from cordis_py import Service


class MemoryService(Service):
    def __init__(self, ctx):
        self._lock = RLock()
        self._provider = None
        super().__init__(ctx, "memory")

    def register_provider(self, provider):
        if any(not callable(getattr(provider, name, None)) for name in ("add", "search", "forget")):
            raise ValueError("记忆 provider 无效")
        with self._lock:
            if self._provider is not None:
                raise ValueError("记忆 provider 已注册")
            self._provider = provider
        def dispose():
            with self._lock:
                if self._provider is provider:
                    self._provider = None
        return dispose

    def _call(self, method, *args):
        with self._lock:
            provider = self._provider
        if provider is None:
            return {"error": "用户记忆服务不可用"}
        return getattr(provider, method)(*args)

    def add(self, content, scope="user"):
        return self._call("add", content, scope)

    def search(self, query, limit=10, scope=None):
        return self._call("search", query, limit, scope)

    def forget(self, identifier):
        return self._call("forget", identifier)
