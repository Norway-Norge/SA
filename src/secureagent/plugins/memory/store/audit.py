"""Attribute memory mutations at trusted entry points, outside tool arguments."""
from contextlib import contextmanager
from contextvars import ContextVar

from secureagent.security.observations import current_session


write_origin: ContextVar[tuple[str, str | None]] = ContextVar(
    "memory_write_origin", default=("host", None)
)


@contextmanager
def review_write(session_id: str | None):
    # 恢复旧任务时只认入队时的会话，缺失时也不借用触发恢复的会话。
    token = write_origin.set(("review", session_id))
    try:
        yield
    finally:
        write_origin.reset(token)


@contextmanager
def tool_write():
    # 后台提取同样通过工具执行链写入，保留外层标记。
    if write_origin.get()[0] == "review":
        yield
        return
    token = write_origin.set(("tool", current_session()))
    try:
        yield
    finally:
        write_origin.reset(token)
