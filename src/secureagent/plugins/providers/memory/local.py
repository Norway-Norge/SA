"""SQLite memory provider, isolated by scope and trusted workspace identity."""
import os
import json
import sqlite3
import uuid
from contextlib import closing
from pathlib import Path

from secureagent.capabilities.memory.bm25 import rank_texts
from secureagent.capabilities.memory.memory_service import MemoryService
from secureagent.capabilities.memory.temporal import derive_temporal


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
            db.execute("CREATE TABLE IF NOT EXISTS memory_temporal (memory_id TEXT PRIMARY KEY, data TEXT NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS memory_supersession (old_id TEXT PRIMARY KEY, new_id TEXT, superseded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)")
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
        temporal = derive_temporal(content)
        project_key = self.project_key if scope == "project" else ""
        with closing(self._open()) as db, db:
            identifier = str(uuid.uuid4())
            created = bool(db.execute(
                "INSERT OR IGNORE INTO memories (id, content, scope, project_key) VALUES (?, ?, ?, ?)",
                (identifier, content, scope, project_key)).rowcount)
            if not created:
                identifier = db.execute("SELECT id FROM memories WHERE scope = ? AND project_key = ? AND content = ?",
                                        (scope, project_key, content)).fetchone()[0]
                retired = db.execute('SELECT new_id FROM memory_supersession WHERE old_id=?', (identifier,)).fetchone()
                if retired:
                    return {'error': '相同内容的旧记忆已被替代', 'code': 'MEMORY_SUPERSEDED', 'id': identifier, 'superseded_by': retired[0]}
                old = db.execute('SELECT data FROM memory_temporal WHERE memory_id=?', (identifier,)).fetchone()
                old_data = json.loads(old[0]) if old else None
                if temporal and (not old_data or any(old_data.get(k) != temporal.get(k) for k in ('event_date', 'state'))):
                    return {'error': '相同文字对应不同或未知时间，请明确日期后重新保存', 'code': 'MEMORY_TEMPORAL_CONFLICT', 'id': identifier}
            elif temporal:
                db.execute('INSERT INTO memory_temporal (memory_id, data) VALUES (?, ?)',
                           (identifier, json.dumps(temporal, ensure_ascii=False)))
        return {"id": identifier, "scope": scope, "created": created}

    def search(self, query, limit=10, scope=None):
        if (not isinstance(query, str) or len(query) > 500 or "\x00" in query
                or type(limit) is not int or not 1 <= limit <= 50
                or (scope is not None and (not isinstance(scope, str) or scope not in SCOPES))):
            return {"error": "检索参数无效"}
        # Apply visibility before computing corpus statistics and ranking.
        try:
            with closing(self._open_read()) as db:
                has_supersession = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='memory_supersession'").fetchone()
                rows = db.execute(
                    "SELECT id, content, created_at, scope FROM memories "
                    "WHERE (scope IN ('user', 'global') OR (scope = 'project' AND project_key = ?)) "
                    "AND (? IS NULL OR scope = ?) " + ("AND id NOT IN (SELECT old_id FROM memory_supersession) " if has_supersession else "") + "ORDER BY created_at DESC, rowid DESC",
                    (self.project_key, scope, scope)).fetchall()
                has_temporal = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='memory_temporal'").fetchone()
                temporal_rows = dict(db.execute('SELECT memory_id, data FROM memory_temporal').fetchall()) if has_temporal else {}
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
        return {"memories": [{"id": row[0], "content": row[1], "created_at": row[2], "scope": row[3],
                              **({'temporal': json.loads(temporal_rows[row[0]])} if row[0] in temporal_rows else {})}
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
            if changed:
                db.execute('DELETE FROM memory_temporal WHERE memory_id=?', (identifier,))
                db.execute('UPDATE memory_supersession SET new_id=NULL WHERE new_id=?', (identifier,))
                db.execute('DELETE FROM memory_supersession WHERE old_id=?', (identifier,))
        return {"deleted": bool(changed)}

    def replace(self, identifier, expected_content, content):
        try:
            identifier = str(uuid.UUID(identifier))
        except (ValueError, AttributeError, TypeError):
            return {"error": "记忆 ID 无效"}
        if (not isinstance(expected_content, str) or not isinstance(content, str)
                or not content.strip() or len(content) > 4000 or "\x00" in content):
            return {"error": "记忆内容无效"}
        content = content.strip()
        temporal = derive_temporal(content)
        with closing(self._open()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT content, scope, project_key FROM memories WHERE id=? AND "
                "(scope IN ('user','global') OR (scope='project' AND project_key=?))",
                (identifier, self.project_key)).fetchone()
            if row is None:
                return {"error": "记忆不存在或不可访问", "code": "MEMORY_NOT_FOUND"}
            if row[0] != expected_content:
                return {"error": "记忆已变化，请重新检索后再修改", "code": "MEMORY_CONFLICT"}
            if db.execute('SELECT 1 FROM memory_supersession WHERE old_id=?', (identifier,)).fetchone():
                return {'error': '旧记忆已被替代，无法直接修改', 'code': 'MEMORY_SUPERSEDED'}
            existing_temporal = db.execute('SELECT data FROM memory_temporal WHERE memory_id=?', (identifier,)).fetchone()
            previous = json.loads(existing_temporal[0]) if existing_temporal else {}
            if temporal and temporal.get('state') == 'planned' and previous.get('state') != 'planned':
                return {'error': '未来计划不能直接替换当前事实，请新增计划记忆', 'code': 'MEMORY_PLAN_CONFLICT'}
            other = db.execute("SELECT id FROM memories WHERE scope=? AND project_key=? AND content=? AND id<>?",
                               (row[1], row[2], content, identifier)).fetchone()
            if other:
                return {"error": "相同记忆已存在", "code": "MEMORY_DUPLICATE", "existing_id": other[0]}
            db.execute("UPDATE memories SET content=? WHERE id=? AND content=?", (content, identifier, expected_content))
            db.execute('DELETE FROM memory_temporal WHERE memory_id=?', (identifier,))
            if temporal:
                db.execute('INSERT INTO memory_temporal (memory_id, data) VALUES (?, ?)',
                           (identifier, json.dumps(temporal, ensure_ascii=False)))
        return {"id": identifier, "scope": row[1], "replaced": True}

    def get(self, identifier):
        try:
            identifier = str(uuid.UUID(identifier))
        except (ValueError, AttributeError, TypeError):
            return {'error': '记忆 ID 无效'}
        with closing(self._open_read()) as db:
            row = db.execute("SELECT id, content, created_at, scope FROM memories WHERE id=? AND "
                "(scope IN ('user','global') OR (scope='project' AND project_key=?))", (identifier, self.project_key)).fetchone()
            if not row:
                return {'found': False}
            tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            link = db.execute('SELECT new_id, superseded_at FROM memory_supersession WHERE old_id=?', (identifier,)).fetchone() if 'memory_supersession' in tables else None
            temporal = db.execute('SELECT data FROM memory_temporal WHERE memory_id=?', (identifier,)).fetchone() if 'memory_temporal' in tables else None
        item = {'id': row[0], 'content': row[1], 'created_at': row[2], 'scope': row[3],
                'status': 'superseded' if link else 'active'}
        if link:
            item.update(superseded_by=link[0], superseded_at=link[1])
        if temporal:
            item['temporal'] = json.loads(temporal[0])
        return {'found': True, 'memory': item}

    def supersede(self, identifier, expected_content, content):
        try:
            identifier = str(uuid.UUID(identifier))
        except (ValueError, AttributeError, TypeError):
            return {'error': '记忆 ID 无效'}
        if (not isinstance(expected_content, str) or not isinstance(content, str)
                or not content.strip() or len(content) > 4000 or '\x00' in content):
            return {'error': '记忆内容无效'}
        content = content.strip()
        temporal = derive_temporal(content)
        with closing(self._open()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute("SELECT content, scope, project_key FROM memories WHERE id=? AND "
                "(scope IN ('user','global') OR (scope='project' AND project_key=?))", (identifier, self.project_key)).fetchone()
            if not row:
                return {'error': '记忆不存在或不可访问', 'code': 'MEMORY_NOT_FOUND'}
            if row[0] != expected_content:
                return {'error': '记忆已变化，请重新检索', 'code': 'MEMORY_CONFLICT'}
            link = db.execute('SELECT new_id FROM memory_supersession WHERE old_id=?', (identifier,)).fetchone()
            if link:
                return {'error': '记忆已被替代', 'code': 'MEMORY_SUPERSEDED', 'superseded_by': link[0]}
            if content == row[0]:
                return {'error': '新旧记忆内容相同', 'code': 'MEMORY_DUPLICATE'}
            old_time = db.execute('SELECT data FROM memory_temporal WHERE memory_id=?', (identifier,)).fetchone()
            if temporal and temporal.get('state') == 'planned' and (json.loads(old_time[0]) if old_time else {}).get('state') != 'planned':
                return {'error': '未来计划不能直接替代当前事实', 'code': 'MEMORY_PLAN_CONFLICT'}
            existing = db.execute('SELECT id FROM memories WHERE scope=? AND project_key=? AND content=?', (row[1], row[2], content)).fetchone()
            if existing:
                return {'error': '目标内容已存在，请先核对', 'code': 'MEMORY_DUPLICATE', 'id': existing[0]}
            new_id = str(uuid.uuid4())
            db.execute('INSERT INTO memories (id, content, scope, project_key) VALUES (?, ?, ?, ?)', (new_id, content, row[1], row[2]))
            if temporal:
                db.execute('INSERT INTO memory_temporal (memory_id, data) VALUES (?, ?)', (new_id, json.dumps(temporal, ensure_ascii=False)))
            db.execute('INSERT INTO memory_supersession (old_id, new_id) VALUES (?, ?)', (identifier, new_id))
        return {'superseded': True, 'id': identifier, 'superseded_by': new_id, 'scope': row[1]}


def installer(path, workspace):
    def install(scope, ctx):
        # The provider plugin owns both the shared service and its backend.
        service = MemoryService(ctx)
        provider = LocalMemory(path, workspace)
        for name in ("add", "search", "forget", "replace", "get", "supersede"):
            setattr(provider, name, scope.guard(getattr(provider, name)))
        scope.register_cleanup(service.register_provider(provider))
    return install
