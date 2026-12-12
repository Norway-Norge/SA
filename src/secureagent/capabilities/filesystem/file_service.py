"""Shared types and contract for filesystem providers."""

from dataclasses import dataclass
from typing import Callable, ContextManager, Iterator, Protocol

MAX_CREATE_BYTES = 256 * 1024


@dataclass(frozen=True)
class FileTarget:
    # The key is provider-owned. Consumers must not interpret it as a path.
    key: str
    display_path: str


class ReadStream(Protocol):
    """A bounded-chunk read; finish returns a version only after a stable complete read."""
    target: FileTarget
    def chunks(self) -> Iterator[bytes]: ...
    def finish(self) -> tuple[object, int] | None: ...


class FileSystem(Protocol):
    """Trusted provider contract; versions and target keys are provider-owned.

    replace_observed must check the version immediately before publication or
    refuse the write; this does not imply cross-process atomic compare-and-swap.
    An uncertain mutation must not be retried by the provider. This interface
    alone does not provide authorization or a remote workspace boundary.
    """
    def resolve(self, path: str) -> FileTarget: ...
    def open_read(self, path: str) -> ContextManager[ReadStream]: ...
    def create_file(self, path: str, content: bytes) -> dict: ...
    def read_observed(self, target: FileTarget, version: object, *, max_bytes: int | None = None) -> bytes | None: ...
    def current_version(self, target: FileTarget) -> object | None: ...
    def replace_observed(self, path: str, target: FileTarget, version: object,
                         content: bytes, kind: str,
                         check: Callable[[], tuple[bool, str]] | None = None) -> dict: ...
