"""Local file enumeration and text search within the configured scan limits."""

import fnmatch
import os
import re
import stat
from pathlib import Path

from secureagent.capabilities.filesystem.file_search_service import validate_glob_pattern
from secureagent.security.workspace import Workspace, WorkspaceError, is_link_or_reparse

GLOB_WALK_LIMIT = 50_000
MAX_FILE_BYTES = 256 * 1024
MAX_SCAN_FILES = 1000
MAX_SAVED_MATCHES = 10_000


def _glob(workspace: Workspace, pattern: str, path: str) -> dict:
    """Enumerate matching regular files under an authorized starting directory."""
    parts = validate_glob_pattern(pattern)
    if not parts:
        raise ValueError("glob 模式不能为空")
    if any(part.casefold() == "node_modules" for part in Path(path).parts):
        raise ValueError("glob 不遍历 node_modules")
    expressions = [None if part == "**" else re.compile(fnmatch.translate(part)) for part in parts]

    def matches(names: tuple[str, ...]) -> bool:
        positions = {0}
        for name in names:
            next_positions = set()
            for index in positions:
                while index < len(expressions) and expressions[index] is None:
                    next_positions.add(index)
                    index += 1
                if index < len(expressions) and expressions[index] is not None and expressions[index].fullmatch(name):
                    next_positions.add(index + 1)
            positions = next_positions
        return any(all(expression is None for expression in expressions[index:]) for index in positions)

    root = workspace.resolve_read(path, directory=True)
    stack = [root]
    found: list[tuple[int, str]] = []
    scanned = 0
    incomplete = False
    while stack:
        directory = stack.pop()
        try:
            # Re-check every directory before opening it; this is not atomic with scandir.
            workspace.resolve_read(str(directory), directory=True).relative_to(root)
            with os.scandir(directory) as entries:
                for entry in entries:
                    if scanned >= GLOB_WALK_LIMIT:
                        incomplete = True
                        break
                    scanned += 1
                    if workspace.exclude_entry(entry.name) or entry.name.casefold() == "node_modules":
                        continue
                    candidate = Path(entry.path)
                    try:
                        if is_link_or_reparse(candidate):
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(candidate)
                        elif entry.is_file(follow_symlinks=False) and matches(candidate.relative_to(root).parts):
                            resolved = workspace.resolve_read(str(candidate))
                            resolved.relative_to(root)
                            info = resolved.stat()
                            if stat.S_ISREG(info.st_mode):
                                found.append((info.st_mtime_ns, str(resolved)))
                    except (OSError, ValueError):
                        incomplete = True
            if scanned >= GLOB_WALK_LIMIT:
                break
        except (OSError, ValueError):
            incomplete = True
    found.sort(key=lambda item: (-item[0], item[1]))
    return {"files": [name for _, name in found], "entries_scanned": scanned,
            "truncated": incomplete, "walk_limit": GLOB_WALK_LIMIT,
            "directories_included": False,
            "excluded": "策略排除项、链接及 node_modules 不列出；目录与空目录不返回"}


def _search(workspace: Workspace, path: str, query: str) -> dict:
    root = workspace.resolve_read(path, directory=True)
    matches: list[dict] = []
    scanned = 0
    truncated = False
    for directory, dirs, files in os.walk(root, followlinks=False):
        base = Path(directory)
        dirs[:] = sorted(d for d in dirs if d not in {".venv", "__pycache__"}
                         and not workspace.exclude_entry(d)
                         and not is_link_or_reparse(base / d))
        for name in sorted(files):
            if workspace.exclude_entry(name):
                continue
            if scanned >= MAX_SCAN_FILES or len(matches) >= MAX_SAVED_MATCHES:
                truncated = True
                break
            scanned += 1
            candidate = base / name
            try:
                try:
                    relative = str(candidate.relative_to(workspace.root))
                except ValueError:
                    relative = str(candidate)
                target = workspace.resolve_read(str(candidate))
                target.relative_to(root)
                with target.open("rb") as stream:
                    data = stream.read(MAX_FILE_BYTES + 1)
                if len(data) > MAX_FILE_BYTES or b"\x00" in data:
                    continue
                for number, line in enumerate(data.decode("utf-8").splitlines(), 1):
                    if query.casefold() in line.casefold():
                        matches.append({"path": relative, "line": number, "text": line[:500]})
                        if len(matches) >= MAX_SAVED_MATCHES:
                            truncated = True
                            break
            except (OSError, UnicodeDecodeError, WorkspaceError, ValueError):
                continue
        if truncated:
            break
    return {"matches": matches, "files_scanned": scanned, "truncated": truncated}


class LocalFileSearch:
    def __init__(self, workspace: Workspace):
        self.workspace = workspace

    def search(self, path, query):
        return _search(self.workspace, path, query)

    def glob(self, pattern, path="."):
        return _glob(self.workspace, pattern, path)


def installer(workspace):
    def install(scope, ctx):
        provider = LocalFileSearch(workspace)
        provider.search = scope.guard(provider.search)
        provider.glob = scope.guard(provider.glob)
        # 注册能力提供方，并在插件卸载时撤销注册。
        scope.register_cleanup(ctx.fileSearch.register_provider("local", provider))
    return install
