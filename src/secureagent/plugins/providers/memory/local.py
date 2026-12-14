"""Local memory provider shared by JSON and SQLite persistence."""
import json
import os
import sqlite3
import uuid
from contextlib import closing, contextmanager
from pathlib import Path

from secureagent.capabilities.memory.bm25 import rank_texts
from secureagent.capabilities.memory.memory_service import MemoryService, lookup_origin
from secureagent.capabilities.memory.scanner import project_entry, write_rejection
from secureagent.capabilities.memory.temporal import derive_temporal
from .schema import VERSION
from .storage import MemoryStorage, open_sqlite


SCOPES = frozenset({"global", "user", "project"})
_VISIBLE = "(scope IN ('user','global') OR (scope='project' AND project_key=?))"


def _audit(db, op, identifier, successor=None):
    # 与实际变更同一事务提交，审计不保留正文或已遗忘的内容。
    db.execute("INSERT INTO audit (id, op, entry_id, successor_id) VALUES (?, ?, ?, ?)",
               (str(uuid.uuid4()), op, identifier, successor))


def _encode(temporal):
    return json.dumps(temporal, ensure_ascii=False) if temporal else None


class LocalMemory:
    def __init__(self, path, workspace, *, storage=None):
        # 显式文件路径保留给独立 SQLite 调用方；插件通过 Profile 选择存储。
        self.store = MemoryStorage(path, storage) if storage is not None else None
        self.path = self.store.path if self.store else Path(path)
        self.project_key = os.path.normcase(str(Path(workspace).resolve(strict=True)))
        self.lifecycle = None

    def register_lifecycle(self, lifecycle):
        if self.lifecycle is not None:
            raise ValueError("记忆管理插件已经注册")
        self.lifecycle = lifecycle

        def dispose():
            if self.lifecycle is lifecycle:
                self.lifecycle = None
        return dispose

    def _changed(self, db, op, identifier, successor=None):
        _audit(db, op, identifier, successor)
        lifecycle = self.lifecycle
        if lifecycle is not None:
            lifecycle.after_change(db, op, identifier, successor, _audit)

    def record_activity(self, items, source):
        lifecycle = self.lifecycle
        if lifecycle and source in ("auto", "tool", "hit"):
            with self._transaction(write=True) as db:
                lifecycle.record(db, items, source, _VISIBLE, self.project_key, _audit)

    def set_pinned(self, identifier, pinned):
        if type(pinned) is not bool or not isinstance(identifier, str):
            raise ValueError("记忆置顶参数无效")
        with self._transaction(write=True) as db:
            changed = db.execute(f"""UPDATE entries SET pinned=?, stale_since=NULL
                WHERE id=? AND pinned<>? AND superseded_at IS NULL AND {_VISIBLE}""",
                                 (pinned, identifier, pinned, self.project_key)).rowcount
            if changed:
                self._changed(db, "pin" if pinned else "unpin", identifier)
            return bool(changed)

    def _open(self):
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        return open_sqlite(self.path)

    def _open_read(self):
        if self.path.exists():
            with closing(sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)) as reader:
                if reader.execute("PRAGMA user_version").fetchone()[0] == VERSION:
                    return open_sqlite(self.path, readonly=True)
        return self._open()

    @contextmanager
    def _transaction(self, *, write=False):
        if self.store:
            with self.store.transaction(write) as db:
                yield db
        else:
            with closing(self._open() if write else self._open_read()) as db, db:
                yield db

    def add(self, content, scope="user"):
        if not isinstance(content, str) or not content.strip() or len(content) > 4000 or "\x00" in content:
            return {"error": "记忆内容必须为 1 至 4000 个字符"}
        if not isinstance(scope, str) or scope not in SCOPES:
            return {"error": "记忆作用域无效"}
        content = content.strip()
        temporal = derive_temporal(content)
        if rejection := write_rejection(content, temporal):
            return rejection
        project_key = self.project_key if scope == "project" else ""
        with self._transaction(write=True) as db:
            identifier = str(uuid.uuid4())
            created = bool(db.execute(
                "INSERT INTO entries (id, content, scope, project_key, temporal, updated_at) VALUES (?, ?, ?, ?, ?, CURRENT_TIMESTAMP) "
                "ON CONFLICT(scope, project_key, content) DO NOTHING",
                (identifier, content, scope, project_key, _encode(temporal))).rowcount)
            if created:
                self._changed(db, "add", identifier)
            else:
                identifier, retired, successor, previous = db.execute(
                    "SELECT id, superseded_at, superseded_by, temporal FROM entries "
                    "WHERE scope=? AND project_key=? AND content=?", (scope, project_key, content)).fetchone()
                if retired is not None:
                    return {"error": "相同内容的旧记忆已被替代", "code": "MEMORY_SUPERSEDED",
                            "id": identifier, "superseded_by": successor}
                old_data = json.loads(previous) if previous else {}
                if temporal and any(old_data.get(k) != temporal.get(k) for k in ("event_date", "state")):
                    return {"error": "相同文字对应不同或未知时间，请明确日期后重新保存",
                            "code": "MEMORY_TEMPORAL_CONFLICT", "id": identifier}
        return {"id": identifier, "scope": scope, "created": created}

    def search(self, query, limit=10, scope=None):
        if (not isinstance(query, str) or len(query) > 500 or "\x00" in query
                or type(limit) is not int or not 1 <= limit <= 50
                or (scope is not None and (not isinstance(scope, str) or scope not in SCOPES))):
            return {"error": "检索参数无效"}
        # Apply visibility before computing corpus statistics and ranking.
        try:
            with self._transaction() as db:
                lifecycle = self.lifecycle
                condition, params = "1", ()
                if lifecycle and lookup_origin.get() == "auto":
                    condition, params = lifecycle.auto_filter()
                rows = db.execute(
                    f"SELECT id, content, created_at, scope, temporal FROM entries WHERE {_VISIBLE} "
                    f"AND (? IS NULL OR scope=?) AND superseded_at IS NULL AND {condition} "
                    "ORDER BY pinned DESC, created_at DESC, rowid DESC",
                    (self.project_key, scope, scope, *params)).fetchall()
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
        except (ValueError, OSError, sqlite3.DatabaseError):
            if self.store is None:
                raise
            return {"code": "MEMORY_STORE_UNAVAILABLE", "error": "无法读取记忆库，请检查存储格式和文件完整性。"}
        # 主动查询保留可遗忘的 ID。自动召回和去重在计算 BM25、分页之前排除风险项。
        items = [project_entry({"id": row[0], "content": row[1], "created_at": row[2], "scope": row[3],
                                **({"temporal": json.loads(row[4])} if row[4] else {})})
                 for row in rows]
        if lookup_origin.get() in ("auto", "dedup"):
            items = [item for item in items if not item.get("blocked")]
        query = query.strip()
        fallback = False
        if query:
            scores = rank_texts(query, [item["content"] for item in items])
            matches = [(score, item) for score, item in zip(scores, items) if score > 0]
            if matches:
                # Python's stable sort retains recency order for equal scores.
                matches.sort(key=lambda pair: pair[0], reverse=True)
                items = [item for _, item in matches]
            else:
                # Like dsh-memory, label recency fallback so it cannot look like a match.
                fallback = True
        return {"memories": items[:limit], "truncated": len(items) > limit,
                "total": len(items), "fallback": fallback}

    def forget(self, identifier):
        try:
            identifier = str(uuid.UUID(identifier))
        except (ValueError, AttributeError, TypeError):
            return {"error": "记忆 ID 无效"}
        with self._transaction(write=True) as db:
            changed = db.execute(f"DELETE FROM entries WHERE id=? AND {_VISIBLE}",
                                 (identifier, self.project_key)).rowcount
            if changed:
                db.execute("UPDATE entries SET superseded_by=NULL WHERE superseded_by=?", (identifier,))
                self._changed(db, "forget", identifier)
        return {"deleted": bool(changed)}

    def get(self, identifier):
        try:
            identifier = str(uuid.UUID(identifier))
        except (ValueError, AttributeError, TypeError):
            return {"error": "记忆 ID 无效"}
        with self._transaction() as db:
            row = db.execute("SELECT content, created_at, scope, temporal, superseded_at, superseded_by, "
                             "pinned, access_count, last_recalled_at, last_hit_at, updated_at, stale_since "
                             f"FROM entries WHERE id=? AND {_VISIBLE}", (identifier, self.project_key)).fetchone()
        if not row:
            return {"found": False}
        content, created, scope, temporal, retired, successor, pinned, count, recalled, hit, updated, stale = row
        item = {"id": identifier, "content": content, "created_at": created, "scope": scope,
                "pinned": bool(pinned), "access_count": count, "last_recalled_at": recalled,
                "last_hit_at": hit, "updated_at": updated, "stale_since": stale,
                "status": "superseded" if retired is not None else "active"}
        if retired is not None:
            item.update(superseded_by=successor, superseded_at=retired)
        if temporal:
            item["temporal"] = json.loads(temporal)
        return {"found": True, "memory": project_entry(item)}

    def replace(self, identifier, expected_content, content):
        return self._change(identifier, expected_content, content, supersede=False)

    def supersede(self, identifier, expected_content, content):
        return self._change(identifier, expected_content, content, supersede=True)

    def _change(self, identifier, expected_content, content, *, supersede):
        try:
            identifier = str(uuid.UUID(identifier))
        except (ValueError, AttributeError, TypeError):
            return {"error": "记忆 ID 无效"}
        if (not isinstance(expected_content, str) or not isinstance(content, str)
                or not content.strip() or len(content) > 4000 or "\x00" in content):
            return {"error": "记忆内容无效"}
        content = content.strip()
        temporal = derive_temporal(content)
        if rejection := write_rejection(content, temporal):
            return rejection
        with self._transaction(write=True) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT content, scope, project_key, temporal, superseded_at, superseded_by "
                             f"FROM entries WHERE id=? AND {_VISIBLE}", (identifier, self.project_key)).fetchone()
            if not row:
                return {"error": "记忆不存在或不可访问", "code": "MEMORY_NOT_FOUND"}
            old, scope, project, previous, retired, successor = row
            if old != expected_content:
                return {"error": "记忆已变化，请重新检索", "code": "MEMORY_CONFLICT"}
            if retired is not None:
                return {"error": "记忆已被替代", "code": "MEMORY_SUPERSEDED", "superseded_by": successor}
            if supersede and content == old:
                return {"error": "新旧记忆内容相同", "code": "MEMORY_DUPLICATE"}
            if temporal and temporal.get("state") == "planned" and (not previous or json.loads(previous).get("state") != "planned"):
                return {"error": "未来计划不能直接替代当前事实", "code": "MEMORY_PLAN_CONFLICT"}
            other = db.execute("SELECT id FROM entries WHERE scope=? AND project_key=? AND content=? AND id<>?",
                               (scope, project, content, identifier)).fetchone()
            if other:
                key = "id" if supersede else "existing_id"
                return {"error": "相同记忆已存在", "code": "MEMORY_DUPLICATE", key: other[0]}
            if not supersede:
                db.execute("UPDATE entries SET content=?, temporal=?, updated_at=CURRENT_TIMESTAMP, "
                           "stale_since=NULL WHERE id=?", (content, _encode(temporal), identifier))
                self._changed(db, "replace", identifier)
                return {"id": identifier, "scope": scope, "replaced": True}
            new_id = str(uuid.uuid4())
            db.execute("INSERT INTO entries (id, content, scope, project_key, temporal, updated_at, pinned) "
                       "SELECT ?, ?, scope, project_key, ?, CURRENT_TIMESTAMP, pinned FROM entries WHERE id=?",
                       (new_id, content, _encode(temporal), identifier))
            db.execute("UPDATE entries SET superseded_at=CURRENT_TIMESTAMP, superseded_by=?, pinned=0 WHERE id=?",
                       (new_id, identifier))
            self._changed(db, "supersede", identifier, new_id)
        return {"superseded": True, "id": identifier, "superseded_by": new_id, "scope": scope}


def installer(path, workspace, *, storage="json"):
    def install(scope, ctx):
        # The provider plugin owns both the shared service and its backend.
        service = MemoryService(ctx)
        provider = LocalMemory(path, workspace, storage=storage)
        for name in ("add", "search", "forget", "replace", "get", "supersede",
                     "register_lifecycle", "record_activity", "set_pinned"):
            setattr(provider, name, scope.guard(getattr(provider, name)))
        scope.register_cleanup(service.register_provider(provider))
    return install
