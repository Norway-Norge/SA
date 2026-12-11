"""Durable work records for background memory extraction.

An interrupted extraction can be repeated; an interrupted tool call cannot be
assumed to have failed. The latter is kept as unknown for manual inspection.
"""
import json
import os
import sqlite3
import time
import uuid
from contextlib import closing
from pathlib import Path
from secureagent.capabilities.memory.temporal import source_now


class ReviewQueue:
    def __init__(self, path, workspace):
        self.path = Path(path)
        self.workspace = os.path.normcase(str(Path(workspace).resolve()))

    def _open(self):
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        db = sqlite3.connect(self.path, timeout=2)
        db.execute("CREATE TABLE IF NOT EXISTS review_jobs ("
                   "id TEXT PRIMARY KEY, workspace TEXT NOT NULL, session TEXT, "
                   "text TEXT NOT NULL, state TEXT NOT NULL, entries TEXT, position INTEGER NOT NULL DEFAULT 0, "
                   "owner TEXT, lease REAL, created REAL NOT NULL)")
        columns = {row[1] for row in db.execute('PRAGMA table_info(review_jobs)')}
        if 'observed_at' not in columns:
            try:
                db.execute('ALTER TABLE review_jobs ADD COLUMN observed_at TEXT')
            except sqlite3.OperationalError:
                if 'observed_at' not in {row[1] for row in db.execute('PRAGMA table_info(review_jobs)')}:
                    db.close()
                    raise
        return db

    def enqueue(self, job_id, text, session, observed_at=None):
        with closing(self._open()) as db, db:
            db.execute("INSERT OR IGNORE INTO review_jobs (id, workspace, session, text, state, created, observed_at) "
                       "VALUES (?, ?, ?, ?, 'pending', ?, ?)",
                       (job_id, self.workspace, session, text, time.time(), observed_at or source_now()))

    def claim(self):
        now, owner = time.time(), uuid.uuid4().hex
        with closing(self._open()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("UPDATE review_jobs SET state='pending', owner=NULL, lease=NULL "
                       "WHERE workspace=? AND state='extracting' AND lease < ?", (self.workspace, now))
            db.execute("UPDATE review_jobs SET state='unknown', owner=NULL, lease=NULL "
                       "WHERE workspace=? AND state='applying' AND lease < ?", (self.workspace, now))
            row = db.execute("SELECT id, session, text, state, entries, position, observed_at FROM review_jobs "
                             "WHERE workspace=? AND state IN ('pending', 'ready') ORDER BY created LIMIT 1",
                             (self.workspace,)).fetchone()
            if not row:
                return None
            state = 'extracting' if row[3] == 'pending' else 'applying'
            db.execute("UPDATE review_jobs SET state=?, owner=?, lease=? WHERE id=?",
                       (state, owner, now + 180, row[0]))
            return {"id": row[0], "session": row[1], "text": row[2], "stage": state,
                    "entries": json.loads(row[4]) if row[4] else None, "position": row[5], "owner": owner,
                    "observed_at": row[6]}

    def extracted(self, job, entries):
        with closing(self._open()) as db, db:
            if entries:
                state, payload = 'ready', json.dumps(entries, ensure_ascii=False)
            else:
                state, payload = 'done', None
            return bool(db.execute("UPDATE review_jobs SET state=?, entries=?, text='', owner=NULL, lease=NULL "
                                   "WHERE id=? AND state='extracting' AND owner=?",
                                   (state, payload, job['id'], job['owner'])).rowcount)

    def applied(self, job):
        next_position = job['position'] + 1
        done = next_position >= len(job['entries'])
        with closing(self._open()) as db, db:
            return bool(db.execute("UPDATE review_jobs SET state=?, position=?, entries=?, owner=NULL, lease=NULL "
                                   "WHERE id=? AND state='applying' AND owner=?",
                                   ('done' if done else 'ready', next_position,
                                    None if done else json.dumps(job['entries'], ensure_ascii=False),
                                    job['id'], job['owner'])).rowcount)

    def fail(self, job, state):
        if state not in ('failed', 'unknown'):
            raise ValueError('invalid review state')
        with closing(self._open()) as db, db:
            db.execute("UPDATE review_jobs SET state=?, text='', owner=NULL, lease=NULL "
                       "WHERE id=? AND owner=?", (state, job['id'], job['owner']))
