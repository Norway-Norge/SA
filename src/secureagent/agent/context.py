"""Project persisted session records into independent model messages."""

from copy import deepcopy
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable, Iterable
from secureagent.capabilities.skills.catalog_message import catalog_source


@dataclass(frozen=True)
class MessageSource:
    """Zero-based position in the append-only session records."""

    record_index: int
    message_index: int


@dataclass(frozen=True)
class ContextProjection:
    """Model messages and their corresponding persisted source positions."""

    messages: list[dict[str, Any]]
    sources: tuple[MessageSource, ...]


def project_context(records: Iterable[dict[str, Any]]) -> ContextProjection:
    """Build an isolated, ordered view without changing the original records.

    Version 1 records contain the model-visible message delta for each turn.
    UI data and other record metadata are deliberately excluded. No messages
    are compacted or filtered at this stage.
    """
    messages: list[dict[str, Any]] = []
    sources: list[MessageSource] = []
    for record_index, record in enumerate(records):
        for message_index, message in enumerate(record["agent_messages"]):
            messages.append(deepcopy(message))
            sources.append(MessageSource(record_index, message_index))
    return ContextProjection(messages, tuple(sources))


_context_handler: ContextVar[Any] = ContextVar("sa_context_handler", default=None)
_turn_start: ContextVar[tuple[str, str] | None] = ContextVar("sa_turn_start", default=None)
_turn_data: ContextVar[dict | None] = ContextVar("sa_turn_data", default=None)


def turn_time_now():
    return datetime.now().astimezone().isoformat(timespec='seconds')


@contextmanager
def user_turn(text: str):
    token = _turn_start.set((text, turn_time_now()))
    data = _turn_data.set({})
    try:
        yield
    finally:
        _turn_data.reset(data)
        _turn_start.reset(token)


def current_user_turn():
    return _turn_start.get()


def current_turn_data():
    """Ephemeral plugin state shared by steps of this turn only."""
    return _turn_data.get()


@contextmanager
def model_context(handler: Any):
    token = _context_handler.set(handler)
    try:
        yield
    finally:
        _context_handler.reset(token)


def current_context_handler() -> Any:
    return _context_handler.get()


class ContextCompactionError(Exception):
    pass


class ContextHandler:
    """Replace saved history for model calls without changing turn state."""

    def __init__(self, store: Any, session_id: str, history: list[dict[str, Any]], summarize: Callable, *, turn: int | None = None):
        self.store = store
        self.session_id = session_id
        self.initial_history = deepcopy(history)
        self.history = deepcopy(history)
        self.summarize = summarize
        self.turn = turn
        self.catalog_previously_published = any(catalog_source(message) is not None for message in
            self.store.load_raw_projection(session_id, exclude_turn=turn).messages)

    def messages_for_model(self, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if not self.initial_history:
            return deepcopy(messages)
        history = deepcopy(self.history)
        if history and messages and history[0].get("role") == "system" and messages[0].get("role") == "system":
            history[0] = deepcopy(messages[0])
        return history + deepcopy(messages[len(self.initial_history):])
