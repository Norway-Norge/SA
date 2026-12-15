"""Carry the original statement time across turns and background jobs."""
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime

from secureagent.agent.context import current_user_turn


_review_observed_at: ContextVar[str | None] = ContextVar("memory_statement_time")


def source_now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def observation(value: object) -> dict[str, str] | None:
    """只接受带时区的宿主时间戳，不能把队列中的任意文本拼进系统提示词。"""
    if not isinstance(value, str):
        return None
    try:
        stamp = datetime.fromisoformat(value)
    except ValueError:
        return None
    if stamp.utcoffset() is None:
        return None
    return {"observed_at": stamp.isoformat(timespec="seconds")}


@contextmanager
def review_time(observed_at: str | None):
    # 旧任务可能缺少时间。显式传递空值，避免套用恢复任务的轮次时间。
    token = _review_observed_at.set(observed_at)
    try:
        yield
    finally:
        _review_observed_at.reset(token)


def current_observation() -> dict[str, str] | None:
    turn = current_user_turn()
    return observation(_review_observed_at.get(turn[1] if turn else None))
