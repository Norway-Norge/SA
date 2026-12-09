"""Pin the local provider while local recycle operations are in progress."""

from contextlib import contextmanager
from secureagent.capabilities.filesystem.file_service import LocalFileSystem
from secureagent.security.workspace import WorkspaceError


@contextmanager
def local_recycle_operation(fs):
    with fs.operation() as backend:
        if not isinstance(backend.provider, LocalFileSystem):
            raise WorkspaceError("当前文件系统 provider 不支持本地回收操作")
        yield
