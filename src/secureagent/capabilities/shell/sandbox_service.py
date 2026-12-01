"""Cordis seam for preparing confined process launches."""

from threading import RLock
from cordis_py import Service


class SandboxUnavailable(RuntimeError):
    pass


class SandboxService(Service):
    def __init__(self, ctx):
        self._lock = RLock()
        self._provider = None
        super().__init__(ctx, "sandbox")

    def register_provider(self, provider):
        if not callable(getattr(provider, "prepare", None)):
            raise ValueError("沙箱 provider 无效")
        with self._lock:
            if self._provider is not None:
                raise ValueError("沙箱 provider 已注册")
            self._provider = provider
        def dispose():
            with self._lock:
                if self._provider is provider:
                    self._provider = None
        return dispose

    def prepare(self, argv, policy):
        with self._lock:
            provider = self._provider
        if provider is None:
            raise SandboxUnavailable("沙箱 provider 不可用")
        return provider.prepare(argv, policy)
