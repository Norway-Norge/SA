"""Contribute relevant memory as ephemeral context for each model request."""
import json
import logging
import uuid
from secureagent.capabilities.memory.context import render_recall
from secureagent.capabilities.memory.memory_service import memory_lookup
from secureagent.capabilities.memory.temporal import source_now

log = logging.getLogger("secureagent.memory")


def install(scope, ctx):
    async def recall(messages, user_input, dispatcher, next_hook):
        prepared = await next_hook()
        if not isinstance(user_input, str) or not user_input.strip():
            return prepared
        try:
            call = {"id": "memory-recall-" + uuid.uuid4().hex, "function": {
                "name": "memory_search", "arguments": json.dumps({"query": user_input[:500], "limit": 5}, ensure_ascii=False)}}
            with memory_lookup("auto"):
                result = json.loads(dispatcher.execute(call)["content"])
            entries = result.get("memories")
            if result.get("error") or result.get("fallback") or not isinstance(entries, list) or not entries:
                return prepared
            block, _ = render_recall(entries, source_now())
            if not block:
                return prepared
            return [*prepared, {"role": "user", "content": block}]
        except Exception:
            log.warning("自动召回不可用，继续原请求")
            return prepared
    scope.register_cleanup(ctx.on("agent/prepare-messages", recall))
