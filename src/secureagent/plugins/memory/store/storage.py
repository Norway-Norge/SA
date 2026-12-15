"""Local memory persistence. JSON is the default, SQLite is opt-in."""
import json
import os
import sqlite3
import tempfile
import time
from contextlib import closing, contextmanager
from pathlib import Path
from threading import RLock

from .schema import initialize, restore, snapshot, upgrade_document


def open_sqlite(path, *, readonly=False, existing=False):
    if readonly:
        db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=10)
    else:
        db = sqlite3.connect(path, timeout=10)
    try:
        if not readonly:
            db.execute("BEGIN IMMEDIATE")
        initialize(db, existing=readonly or existing)
        db.commit()
        return db
    except BaseException:
        db.close()
        raise


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("记忆 JSON 键重复")
    return result


def _read_document(path, *, migrate=False):
    data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique)
    if upgrade_document(data) and migrate:
        with closing(open_sqlite(":memory:")) as db:
            restore(db, data)
        _publish_json(path, data)
    return data


@contextmanager
def _temporary(target):
    # 临时文件与目标同目录，写入失败时保留原始文件。
    with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".memory-", delete=False) as file:
        temp = Path(file.name)
    try:
        yield temp
        os.replace(temp, target)
    finally:
        temp.unlink(missing_ok=True)


def _publish_json(target, data):
    with _temporary(target) as temp:
        with temp.open("w", encoding="utf-8", newline="\n") as file:
            json.dump(data, file, ensure_ascii=False, indent=2, allow_nan=False)
            file.write("\n")
            file.flush()
            os.fsync(file.fileno())


def _load_sqlite(path):
    # 旧库只读打开，旧表升级仅在内存副本上执行。
    deadline = time.monotonic() + 10

    def check_busy(status, remaining, total):
        if status in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED) and time.monotonic() >= deadline:
            raise TimeoutError("记忆数据库被占用")

    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=10)) as source:
        with closing(sqlite3.connect(":memory:")) as db:
            source.backup(db, progress=check_busy)
            if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table'").fetchone():
                raise ValueError("记忆库为空或不完整")
            initialize(db)
            return snapshot(db)


def _publish_database(target, data):
    with _temporary(target) as temp:
        with closing(open_sqlite(temp)) as db, db:
            restore(db, data)
        if _load_sqlite(temp) != data:
            raise ValueError("SQLite 记忆迁移校验失败")


_process_lock = RLock()


@contextmanager
def _exclusive(directory):
    # 原子替换只能保护单次发布。读、改、写整个周期需同时防止跨线程和跨进程覆盖。
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with _process_lock, (directory / ".lock").open("a+b") as lock:
        if os.name == "nt":
            import msvcrt
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX)
        # 关闭文件描述符时释放锁，进程异常退出也不会留下持久锁。
        yield


class MemoryStorage:
    """One active store per OS user, shared by all workspaces."""

    def __init__(self, root, storage):
        if storage not in ("json", "sqlite"):
            raise ValueError("未知记忆存储格式")
        self.directory = Path(root) / "stores"
        self.json = self.directory / "memory.json"
        self.sqlite = self.directory / "memory.db"
        self.path = self.json if storage == "json" else self.sqlite
        self._ready = False

    def _prepare(self):
        other = self.sqlite if self.path == self.json else self.json
        if self._ready:
            if not self.path.is_file() or other.exists():
                raise ValueError("记忆库已切换或丢失，请检查配置并重启")
            return
        if other.exists():
            # 若上次切换在发布后中断，只有两个副本完全一致时才能继续。
            if not self.path.exists():
                self._publish(_load_sqlite(other) if other == self.sqlite else _read_document(other))
            if _read_document(self.json) != _load_sqlite(self.sqlite):
                raise ValueError("JSON 与 SQLite 记忆库不一致，已停止切换")
            other.unlink()
        elif not self.path.exists():
            legacy = self.directory.parent / "user.sqlite3"
            if (self.directory / ".initialized").exists():
                raise ValueError("当前记忆库丢失，已阻止重新导入历史备份")
            if legacy.exists():
                data = _load_sqlite(legacy)
            else:
                with closing(open_sqlite(":memory:")) as empty:
                    data = snapshot(empty)
            self._publish(data)
        if self.path == self.sqlite:
            with closing(sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
                version = db.execute("PRAGMA user_version").fetchone()[0]
            if version in (2, 3):
                open_sqlite(self.path).close()
        marker = self.directory / ".initialized"
        if not marker.exists():
            marker.touch()
        self._ready = True

    def _publish(self, data):
        if self.path == self.json:
            # SQLite 导入与常规 JSON 打开使用同样的完整性检查。
            with closing(open_sqlite(":memory:")) as db:
                restore(db, data)
            _publish_json(self.path, data)
        else:
            _publish_database(self.path, data)

    @contextmanager
    def transaction(self, write):
        with _exclusive(self.directory):
            self._prepare()
            if self.path == self.sqlite:
                with closing(open_sqlite(self.path, readonly=not write, existing=True)) as db, db:
                    yield db
                return
            # JSON 仅在内存中使用 SQL 事务，复用同一套检索、去重和替代逻辑。
            with closing(open_sqlite(":memory:")) as db:
                with db:
                    restore(db, _read_document(self.path, migrate=True))
                before = db.total_changes
                if not write:
                    db.execute("PRAGMA query_only=ON")
                with db:
                    yield db
                if write and db.total_changes != before:
                    _publish_json(self.path, snapshot(db))
