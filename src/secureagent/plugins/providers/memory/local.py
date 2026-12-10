"""SQLite memory provider, isolated by scope and trusted workspace identity."""
import os
import sqlite3
import uuid
from contextlib import closing
from pathlib import Path

from secureagent.capabilities.memory.bm25 import rank_texts


SCOPES = frozenset({"global", "user", "project"})
_CREATE = """CREATE TABLE memories (
    id TEXT PRIMARY KEY, content TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    scope TEXT NOT NULL CHECK (scope IN ('global', 'user', 'project')),
    project_key TEXT NOT NULL,
    CHECK ((scope = 'project' AND project_key <> '') OR
           (scope <> 'project' AND project_key = '')),
    UNIQUE (scope, project_key, content))"""


class LocalMemory:
    def __init__(self, path, workspace):
        self.path = Path(path)
        # Model arguments never choose a project identity.
        self.project_key = os.path.normcase(str(Path(workspace).resolve(strict=True)))

    def _open(self):
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        db = sqlite3.connect(self.path, timeout=10)
        try:
            # Serialize schema creation/migration across simultaneous runtimes.
            db.execute("BEGIN IMMEDIATE")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            columns = [row[1] for row in db.execute("PRAGMA table_info(memories)")]
            if version == 0 and not columns:
                db.execute(_CREATE)
            elif version == 0 and columns == ["id", "content", "created_at"]:
                # Preserve IDs, timestamps and content; old records were user-wide.
                db.execute("ALTER TABLE memories RENAME TO memories_legacy")
                db.execute(_CREATE)
                db.execute("INSERT INTO memories (id, content, created_at, scope, project_key) "
                           "SELECT id, content, created_at, 'user', '' FROM memories_legacy")
                db.execute("DROP TABLE memories_legacy")
            elif version != 1 or columns != ["id", "content", "created_at", "scope", "project_key"]:
                raise ValueError("记忆数据库版本或结构不受支持")
            db.execute("PRAGMA user_version = 1")
            db.commit()
            return db
        except BaseException:
            db.rollback()
            db.close()
            raise

    def _open_read(self):
        """Open an initialized database without acquiring a write transaction."""
        if not self.path.exists():
            return self._open()
        db = sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True, timeout=10)
        try:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            columns = [row[1] for row in db.execute("PRAGMA table_info(memories)")]
            if version == 1 and columns == ["id", "content", "created_at", "scope", "project_key"]:
                return db
            if version == 0 and columns == ["id", "content", "created_at"]:
                db.close()
                return self._open()
            raise ValueError("记忆数据库版本或结构不受支持")
        except BaseException:
            db.close()
            raise

    def add(self, content, scope="user"):
        if not isinstance(content, str) or not content.strip() or len(content) > 4000 or "\x00" in content:
            return {"error": "记忆内容必须为 1 至 4000 个字符"}
        if not isinstance(scope, str) or scope not in SCOPES:
            return {"error": "记忆作用域无效"}
        content = content.strip()
        project_key = self.project_key if scope == "project" else ""
        with closing(self._open()) as db, db:
            identifier = str(uuid.uuid4())
            created = bool(db.execute(
                "INSERT OR IGNORE INTO memories (id, content, scope, project_key) VALUES (?, ?, ?, ?)",
                (identifier, content, scope, project_key)).rowcount)
            if not created:
                identifier = db.execute("SELECT id FROM memories WHERE scope = ? AND project_key = ? AND content = ?",
                                        (scope, project_key, content)).fetchone()[0]
        return {"id": identifier, "scope": scope, "created": created}

    def search(self, query, limit=10, scope=None):
        if (not isinstance(query, str) or len(query) > 500 or "\x00" in query
                or type(limit) is not int or not 1 <= limit <= 50
                or (scope is not None and (not isinstance(scope, str) or scope not in SCOPES))):
            return {"error": "检索参数无效"}
        # Apply visibility before computing corpus statistics and ranking.
        try:
            with closing(self._open_read()) as db:
                rows = db.execute(
                    "SELECT id, content, created_at, scope FROM memories "
                    "WHERE (scope IN ('user', 'global') OR (scope = 'project' AND project_key = ?)) "
                    "AND (? IS NULL OR scope = ?) ORDER BY created_at DESC, rowid DESC",
                    (self.project_key, scope, scope)).fetchall()
        except PermissionError:
            return {"code": "MEMORY_STORE_ACCESS_DENIED",
                    "error": "无法访问或创建本地记忆存储，请检查后端进程和用户记忆目录的权限。"}
        except sqlite3.OperationalError as exc:
            number = getattr(exc, "sqlite_errorcode", None)
            primary = number & 0xff if isinstance(number, int) else None
            if primary in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                return {"code": "MEMORY_STORE_BUSY", "error": "本地记忆数据库暂时被锁定，请稍后重试。"}
            if primary in (sqlite3.SQLITE_READONLY, sqlite3.SQLITE_PERM, sqlite3.SQLITE_AUTH):
                return {"code": "MEMORY_STORE_ACCESS_DENIED", "error": "本地记忆数据库访问被拒绝，请检查后端进程及存储目录权限。"}
            if primary == sqlite3.SQLITE_CANTOPEN:
                return {"code": "MEMORY_STORE_CANNOT_OPEN", "error": "无法打开本地记忆数据库，请检查路径与后端进程的访问权限。"}
            return {"code": "MEMORY_STORE_UNAVAILABLE", "error": "本地记忆数据库操作失败，请检查后端存储状态。"}
        query = query.strip()
        fallback = False
        if query:
            scores = rank_texts(query, [row[1] for row in rows])
            matches = [(score, row) for score, row in zip(scores, rows) if score > 0]
            if matches:
                # Python's stable sort retains recency order for equal scores.
                matches.sort(key=lambda pair: pair[0], reverse=True)
                rows = [row for _, row in matches]
            else:
                # Like dsh-memory, label recency fallback so it cannot look like a match.
                fallback = True
        return {"memories": [{"id": row[0], "content": row[1], "created_at": row[2], "scope": row[3]}
                             for row in rows[:limit]], "truncated": len(rows) > limit,
                "total": len(rows), "fallback": fallback}

    def forget(self, identifier):
        if not isinstance(identifier, str):
            return {"error": "记忆 ID 无效"}
        try:
            identifier = str(uuid.UUID(identifier))
        except (ValueError, AttributeError):
            return {"error": "记忆 ID 无效"}
        with closing(self._open()) as db, db:
            changed = db.execute(
                "DELETE FROM memories WHERE id = ? AND (scope IN ('user', 'global') "
                "OR (scope = 'project' AND project_key = ?))", (identifier, self.project_key)).rowcount
        return {"deleted": bool(changed)}


def installer(path, workspace):
    def install(scope, ctx):
        provider = LocalMemory(path, workspace)
        for name in ("add", "search", "forget"):
            setattr(provider, name, scope.guard(getattr(provider, name)))
        scope.register_cleanup(ctx.memory.register_provider(provider))
    return install
