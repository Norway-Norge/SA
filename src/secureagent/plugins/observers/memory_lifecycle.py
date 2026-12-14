"""Memory retention and activity policy installed independently of the local provider."""
import json
from dataclasses import dataclass

from secureagent.agent.context import current_turn_data
from secureagent.capabilities.memory.context import render_recall
from secureagent.capabilities.memory.memory_service import lookup_origin
from secureagent.capabilities.memory.temporal import source_now


# SQLite 的 CURRENT_TIMESTAMP 使用 UTC。修改、召回和实际命中均可刷新活跃时间。
_ACTIVITY = """max(created_at, coalesce(updated_at,''), coalesce(last_recalled_at,''),
                   coalesce(last_hit_at,''))"""
_EXPIRED = f"julianday('now') - julianday({_ACTIVITY}) >= ?"


@dataclass(frozen=True)
class MemoryLifecycle:
    entries_cap: int = 500
    audit_cap: int = 200
    decay_days: int = 90

    def auto_filter(self):
        # 只读模式也能实时排除过期记录；先过滤再做 BM25 和分页。
        return f"(pinned=1 OR NOT ({_EXPIRED}))", (self.decay_days,)

    def decay(self, db, audit):
        # 项目记忆过期后删除，清理指向它的后继引用并在同一事务中留审计。
        expired = db.execute(f"""SELECT id FROM entries
            WHERE scope='project' AND pinned=0 AND {_EXPIRED}""",
                             (self.decay_days,)).fetchall()
        for (identifier,) in expired:
            db.execute("UPDATE entries SET superseded_by=NULL WHERE superseded_by=?", (identifier,))
            db.execute("DELETE FROM entries WHERE id=?", (identifier,))
            audit(db, "decay", identifier)
        # 用户和全局记忆保留正文，供主动检索恢复。
        db.execute(f"""UPDATE entries SET stale_since=CURRENT_TIMESTAMP
            WHERE scope IN ('user','global') AND pinned=0 AND superseded_at IS NULL
            AND stale_since IS NULL AND {_EXPIRED}""",
                   (self.decay_days,))
        db.execute(f"""UPDATE entries SET stale_since=NULL
            WHERE stale_since IS NOT NULL AND (pinned=1 OR NOT ({_EXPIRED}))""",
                   (self.decay_days,))

    def after_change(self, db, op, identifier, successor, audit):
        """Run inside the same transaction as the change and its audit record."""
        self.decay(db, audit)
        if op in ("add", "supersede", "unpin"):
            count = db.execute("SELECT count(*) FROM entries").fetchone()[0]
            excess = count - self.entries_cap
            if excess > 0:
                # 保护刚刚承诺保存的结果。其余全置顶时允许短暂超出软上限。
                keep = {"supersede": successor, "add": identifier}.get(op, "")
                victims = db.execute(f"""SELECT id FROM entries WHERE pinned=0 AND id<>?
                    ORDER BY access_count ASC, {_ACTIVITY} ASC, rowid ASC LIMIT ?""",
                                     (keep, excess)).fetchall()
                for (victim,) in victims:
                    db.execute("UPDATE entries SET superseded_by=NULL WHERE superseded_by=?", (victim,))
                    db.execute("DELETE FROM entries WHERE id=?", (victim,))
                    audit(db, "evict", victim)
        db.execute("""DELETE FROM audit WHERE rowid IN
            (SELECT rowid FROM audit ORDER BY rowid DESC LIMIT -1 OFFSET ?)""", (self.audit_cap,))

    def record(self, db, items, source, visible, project_key, audit):
        if source == "hit":
            update = "last_hit_at=CURRENT_TIMESTAMP"
        else:
            update = "last_recalled_at=CURRENT_TIMESTAMP"
            if source == "tool":
                update += ", access_count=access_count+1"
        # 记录读取和写回之间可能发生纠正、遗忘或替代，不给新内容记旧账。
        db.executemany(f"""UPDATE entries SET {update}, stale_since=NULL
            WHERE id=? AND content=? AND superseded_at IS NULL AND {visible}""",
                       [(identifier, content, project_key) for identifier, content in items.items()])
        # 先保存本次真实访问，再清理其余过期条目，避免刚返回的记忆立即消失。
        self.decay(db, audit)
        db.execute("""DELETE FROM audit WHERE rowid IN
            (SELECT rowid FROM audit ORDER BY rowid DESC LIMIT -1 OFFSET ?)""", (self.audit_cap,))


def installer(config):
    policy = MemoryLifecycle(config.get("entriesCap", 500), config.get("auditCap", 200),
                             config.get("decayDays", 90))

    def install(scope, ctx):
        scope.register_cleanup(ctx.memory.register_lifecycle(policy))
        turn_key = object()

        def observed(call, message):
            if call.name not in ("memory_search", "memory_get") or call.permission_mode == "read-only":
                return
            source = lookup_origin.get()
            if source == "dedup":
                return
            try:
                result = json.loads(message["content"])
            except (TypeError, ValueError, KeyError):
                return
            if not isinstance(result, dict) or result.get("error") or result.get("status") == "UNKNOWN":
                return
            rows = result.get("memories", [result.get("memory")])
            if not isinstance(rows, list):
                return
            if result.get("fallback"):
                # 自动检索可能恰好过滤掉所有过期记忆；即使没有命中也要记录衰减。
                if source == "auto":
                    ctx.memory.record_activity({}, source)
                return
            if source == "auto":
                # 预算外的候选没有展示给模型，不刷新其活跃时间。
                _, rows = render_recall(rows, source_now())
            items = {r["id"]: r["content"] for r in rows if isinstance(r, dict) and not r.get("blocked")
                     and r.get("status") != "superseded" and isinstance(r.get("id"), str)
                     and isinstance(r.get("content"), str) and r["content"]}
            ctx.memory.record_activity(items, source)
            data = current_turn_data()
            if data is not None:
                data.setdefault(turn_key, {}).update(items)

        def answered(text, dispatcher):
            data = current_turn_data()
            if not data or not isinstance(text, str) or dispatcher.policy.standing_mode() == "read-only":
                return
            # 只把本轮已召回且被答案原文引用的记忆算作命中，不推测语义改写。
            hits = {key: value for key, value in data.pop(turn_key, {}).items() if value in text}
            if hits:
                ctx.memory.record_activity(hits, "hit")

        ctx.on("tools/result", observed)
        scope.register_cleanup(ctx.on("agent/answer", scope.guard(answered)))

    return install
