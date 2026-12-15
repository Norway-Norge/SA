"""Shared logical memory tables and lossless conversion of SA's older schemas."""
import json


VERSION = 4
AUDIT_FIELDS = {
    "source": "TEXT NOT NULL DEFAULT 'unknown' CHECK (source IN ('unknown','host','tool','review','janitor'))",
    "session_id": "TEXT CHECK (session_id IS NULL OR length(session_id) > 0)",
    "scope": "TEXT CHECK (scope IS NULL OR scope IN ('global','user','project'))",
}
MANAGEMENT = {
    "pinned": "INTEGER NOT NULL DEFAULT 0 CHECK (pinned IN (0,1))",
    "access_count": "INTEGER NOT NULL DEFAULT 0 CHECK (access_count >= 0)",
    "last_recalled_at": "TEXT",
    "last_hit_at": "TEXT",
    "updated_at": "TEXT",
    "stale_since": "TEXT",
}
_FIELDS = ", ".join(f"{name} {definition}" for name, definition in MANAGEMENT.items())
_AUDIT_FIELDS = ", ".join(f"{name} {definition}" for name, definition in AUDIT_FIELDS.items())
TABLES = {
    "entries": f"""id TEXT PRIMARY KEY NOT NULL, content TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        scope TEXT NOT NULL CHECK (scope IN ('global','user','project')),
        project_key TEXT NOT NULL, temporal TEXT, superseded_at TEXT, superseded_by TEXT,
        {_FIELDS},
        CHECK ((scope='project') = (project_key<>'')),
        CHECK (length(content) BETWEEN 1 AND 4000 AND instr(content, char(0))=0),
        CHECK (superseded_by IS NULL OR superseded_at IS NOT NULL),
        UNIQUE (scope, project_key, content)""",
    "audit": f"""id TEXT PRIMARY KEY NOT NULL, op TEXT NOT NULL, entry_id TEXT NOT NULL,
        successor_id TEXT, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, {_AUDIT_FIELDS}""",
    "suggestions": """id TEXT PRIMARY KEY NOT NULL, action TEXT NOT NULL, scope TEXT NOT NULL,
        project_key TEXT NOT NULL, content TEXT NOT NULL, target_id TEXT, created_at TEXT NOT NULL""",
    "meta": "key TEXT PRIMARY KEY NOT NULL, value TEXT NOT NULL",
    "identity": "kind TEXT PRIMARY KEY NOT NULL, content TEXT NOT NULL, version INTEGER NOT NULL, updated_at TEXT NOT NULL",
    "identity_history": """id TEXT PRIMARY KEY NOT NULL, kind TEXT NOT NULL, version INTEGER NOT NULL,
        content TEXT NOT NULL, created_at TEXT NOT NULL""",
}


def initialize(db, *, existing=False):
    """Create the six tables or upgrade SA's old SQLite schema in a transaction."""
    # 调用方持有事务；不使用会隐式提交的 executescript。
    version = db.execute("PRAGMA user_version").fetchone()[0]
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if version in (2, 3) and not existing:
        if tables != TABLES.keys() or db.execute(
                "SELECT value FROM meta WHERE key='schema_version'").fetchone() != (str(version),):
            raise ValueError("原记忆库版本或分区不匹配")
        if version == 2:
            for name, definition in MANAGEMENT.items():
                db.execute(f"ALTER TABLE entries ADD COLUMN {name} {definition}")
            db.execute("UPDATE entries SET updated_at=created_at")
        for name, definition in AUDIT_FIELDS.items():
            db.execute(f"ALTER TABLE audit ADD COLUMN {name} {definition}")
        db.execute("UPDATE meta SET value=? WHERE key='schema_version'", (str(VERSION),))
        db.execute(f"PRAGMA user_version = {VERSION}")
        return
    if version == VERSION or existing:
        if version != VERSION or tables != TABLES.keys() or db.execute(
                "SELECT value FROM meta WHERE key='schema_version'").fetchone() != (str(VERSION),):
            raise ValueError("记忆库分区或版本不匹配")
        return
    columns = [r[1] for r in db.execute("PRAGMA table_info(memories)")]
    legacy = ["id", "content", "created_at"]
    if not ((version == 0 and (not tables or (tables == {"memories"} and columns == legacy)))
            or (version == 1 and columns == legacy + ["scope", "project_key"]
                and tables <= {"memories", "memory_temporal", "memory_supersession"})):
        raise ValueError("记忆数据库版本或结构不受支持")

    for table, definition in TABLES.items():
        db.execute(f"CREATE TABLE {table} ({definition})")
    db.execute("INSERT INTO meta VALUES ('schema_version', ?)", (str(VERSION),))
    if "memories" in tables:
        scope = "scope, project_key" if version else "'user', ''"
        db.execute("INSERT INTO entries (id, content, created_at, scope, project_key) "
                   f"SELECT id, content, created_at, {scope} FROM memories ORDER BY rowid")
        db.execute("UPDATE entries SET updated_at=created_at")
        # 保留已删除后继的替代标记，避免旧事实重新进入召回。
        if "memory_temporal" in tables:
            changed = db.execute("UPDATE entries SET temporal=t.data FROM memory_temporal t WHERE entries.id=t.memory_id")
            if changed.rowcount != db.execute("SELECT count(*) FROM memory_temporal").fetchone()[0]:
                raise ValueError("旧记忆时间记录不匹配")
        if "memory_supersession" in tables:
            changed = db.execute("UPDATE entries SET superseded_at=s.superseded_at, superseded_by=s.new_id "
                                 "FROM memory_supersession s WHERE entries.id=s.old_id")
            if changed.rowcount != db.execute("SELECT count(*) FROM memory_supersession").fetchone()[0]:
                raise ValueError("旧记忆替代记录不匹配")
        for table in tables:
            db.execute(f"DROP TABLE {table}")
    db.execute(f"PRAGMA user_version = {VERSION}")


def snapshot(db):
    """A UTF-8 document with six collections, ordered by insertion for BM25 ties."""
    data = {}
    for table in TABLES:
        cursor = db.execute(f"SELECT * FROM {table} ORDER BY rowid")
        columns = [field[0] for field in cursor.description]
        data[table] = [dict(zip(columns, row)) for row in cursor]
    for entry in data["entries"]:
        entry["pinned"] = bool(entry["pinned"])
        if entry["temporal"] is not None:
            entry["temporal"] = json.loads(entry["temporal"])
    return data


def upgrade_document(data):
    """Only old snapshots can omit audit provenance. Never infer it from live entries."""
    if not isinstance(data, dict) or not isinstance(data.get("meta"), list):
        raise ValueError("记忆元数据无效")
    for item in data["meta"]:
        if item == {"key": "schema_version", "value": "2"}:
            if not isinstance(data.get("entries"), list):
                raise ValueError("记忆条目分区无效")
            for row in data["entries"]:
                if not isinstance(row, dict) or MANAGEMENT.keys() & row.keys():
                    raise ValueError("旧记忆结构异常")
                row.update(pinned=False, access_count=0, updated_at=row.get("created_at"),
                           last_recalled_at=None, last_hit_at=None, stale_since=None)
        elif item != {"key": "schema_version", "value": "3"}:
            continue
        if not isinstance(data.get("audit"), list):
            raise ValueError("记忆审计分区无效")
        for row in data["audit"]:
            if not isinstance(row, dict) or AUDIT_FIELDS.keys() & row.keys():
                raise ValueError("旧记忆审计结构异常")
            row.update(source="unknown", session_id=None, scope=None)
        item["value"] = str(VERSION)
        return True
    return False


def restore(db, data):
    """Load a validated document into an empty transaction without creating audit events."""
    if not isinstance(data, dict) or data.keys() != TABLES.keys():
        raise ValueError("记忆分区缺失或未知")
    types = {"version": int, "access_count": int, "pinned": bool}
    db.execute("DELETE FROM meta")
    for table in TABLES:
        columns = [r[1] for r in db.execute(f"PRAGMA table_info({table})")]
        if not isinstance(data[table], list):
            raise ValueError("记忆分区必须是列表")
        sql = f"INSERT INTO {table} VALUES ({','.join('?' for _ in columns)})"
        for record in data[table]:
            if not isinstance(record, dict) or record.keys() != set(columns):
                raise ValueError("记忆记录字段不匹配")
            if table == "entries" and record["temporal"] is not None:
                if not isinstance(record["temporal"], dict):
                    raise ValueError("记忆时间信息无效")
                record = {**record, "temporal": json.dumps(record["temporal"], ensure_ascii=False, allow_nan=False)}
            if any(v is not None and type(v) is not types.get(k, str)
                   for k, v in record.items()):
                raise ValueError("记忆记录字段类型无效")
            db.execute(sql, [record[name] for name in columns])
    initialize(db)
    if db.execute("""SELECT 1 FROM entries old LEFT JOIN entries new ON new.id=old.superseded_by
            WHERE old.superseded_by IS NOT NULL AND (new.id IS NULL OR old.id=new.id
            OR old.scope<>new.scope OR old.project_key<>new.project_key) LIMIT 1""").fetchone():
        raise ValueError("记忆替代关系无效")
