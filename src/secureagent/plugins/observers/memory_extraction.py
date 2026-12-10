"""Asynchronously extract durable memories after a completed user turn."""
import json
import logging
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext

from secureagent.security.observations import current_session, read_session

log = logging.getLogger("secureagent.memory")


def install(scope, ctx):
    pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="sa-memory")
    slots = threading.BoundedSemaphore(8)

    def extract(text, model, dispatcher, session_id):
        try:
            raw = model.extract_memories(text)
            if not isinstance(raw, str) or len(raw) > 12000:
                raise ValueError("invalid extraction")
            entries = json.loads(raw)
            if not isinstance(entries, list) or len(entries) > 3:
                raise ValueError("invalid extraction")
            for entry in entries:
                if (not isinstance(entry, dict) or set(entry) != {"scope", "content"}
                        or entry["scope"] not in ("user", "global", "project")
                        or not isinstance(entry["content"], str) or not entry["content"].strip()
                        or len(entry["content"]) > 4000):
                    raise ValueError("invalid extraction")
            for entry in entries:
                call = {"id": "memory-extract-" + uuid.uuid4().hex, "function": {
                    "name": "memory_add", "arguments": json.dumps(entry, ensure_ascii=False)}}
                with read_session(session_id) if session_id else nullcontext():
                    result = json.loads(dispatcher.execute(call)["content"])
                if result.get("error") or result.get("status") == "UNKNOWN":
                    log.warning("后台记忆保存未完成，未自动重试")
        except Exception:
            log.warning("后台记忆提取失败，未自动重试")

    def completed(text, model, dispatcher):
        if (not isinstance(text, str) or not text.strip() or len(text) > 4000
                or not callable(getattr(model, "extract_memories", None))
                or dispatcher.policy.standing_mode() == "read-only"
                or not slots.acquire(blocking=False)):
            return
        try:
            future = pool.submit(scope.guard(extract), text, model, dispatcher, current_session())
            future.add_done_callback(lambda _: slots.release())
        except RuntimeError:
            slots.release()
            log.warning("后台记忆提取未启动")

    scope.register_cleanup(lambda: pool.shutdown(wait=True, cancel_futures=True))
    scope.register_cleanup(ctx.on("agent/turn-completed", completed))
