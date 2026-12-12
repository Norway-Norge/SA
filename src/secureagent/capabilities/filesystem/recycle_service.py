"""Provider facade for reviewed file removal and recovery."""

from contextlib import contextmanager
from threading import Condition, RLock, get_ident

from cordis_py import Service

from secureagent.security.workspace import WorkspaceError


class RecycleService(Service):
    def __init__(self, ctx):
        self._condition = Condition(RLock())
        self._entry = None
        self._used = False
        self.file_system = None
        # 将此服务注册到 Cordis 上下文，供插件访问。
        super().__init__(ctx, "recycle")

    def register_provider(self, name, provider):
        methods = ("supports_filesystem", "bind_decisions", "_decide",
                   "propose_delete", "propose_restore", "list_items", "decide", "status")
        if (not isinstance(name, str) or not name.strip()
                or any(not callable(getattr(provider, method, None)) for method in methods)):
            raise ValueError("回收站 provider 无效")
        entry = {"provider": provider, "active": 0, "threads": {}, "closing": False}
        with self._condition:
            if self._used:
                raise ValueError("回收站 provider 不支持在运行时替换；请重建工作区")
            self._used = True
            self._entry = entry

        def dispose():
            with self._condition:
                if self._entry is not entry or entry["closing"]:
                    return
                if get_ident() in entry["threads"]:
                    raise RuntimeError("不能从回收站 provider 的调用中卸载自身")
                entry["closing"] = True
                self._entry = None
                while entry["active"]:
                    self._condition.wait()
        return dispose

    @contextmanager
    def _lease(self):
        with self._condition:
            entry = self._entry
            if entry is None or entry["closing"]:
                raise WorkspaceError("回收站 provider 不可用")
            ident = get_ident()
            entry["active"] += 1
            entry["threads"][ident] = entry["threads"].get(ident, 0) + 1
        try:
            yield entry["provider"]
        finally:
            with self._condition:
                entry["active"] -= 1
                entry["threads"][ident] -= 1
                if not entry["threads"][ident]:
                    del entry["threads"][ident]
                self._condition.notify_all()

    def _call(self, method, *args):
        with self._lease() as provider:
            return getattr(provider, method)(*args)

    def bind_decisions(self, actions, handler):
        return self._call("bind_decisions", actions, handler)

    def _decide(self, approval_id, approve):
        return self._call("_decide", approval_id, approve)

    def propose_delete(self, path):
        return self._call("propose_delete", path)

    def propose_restore(self, recycle_id):
        return self._call("propose_restore", recycle_id)

    def list_items(self):
        return self._call("list_items")

    @contextmanager
    def operation(self):
        # 提案与审批提交都要固定当前文件系统，并由回收 Provider 判定兼容性。
        if self.file_system is None:
            yield
            return
        with self.file_system.operation() as backend:
            if not self._call("supports_filesystem", backend.provider):
                raise WorkspaceError("当前文件系统 provider 不支持回收操作")
            yield

    def decide(self, approval_id, approve):
        try:
            with self.operation():
                return self._call("decide", approval_id, approve)
        except WorkspaceError:
            return {"code": "INVALID_APPROVAL", "error": "回收站 provider 不可用"}

    def status(self, approval_id):
        try:
            return self._call("status", approval_id)
        except WorkspaceError:
            return {"status": "UNKNOWN", "message": "回收站 provider 不可用"}
