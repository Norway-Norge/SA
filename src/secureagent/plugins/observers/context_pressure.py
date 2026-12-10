"""Optional pre-request context pressure policy."""

import logging
from openai import OpenAIError

from secureagent.agent.context import ContextCompactionError
from secureagent.agent.reasoning import journal_event

log = logging.getLogger("secureagent.context")


def installer():
    def install(scope, ctx):
        _install(scope, ctx)
    return install


def _install(scope, ctx):
    async def check(handler, messages, tools, step, next_hook):
        if await next_hook():
            return True
        try:
            changed = ctx.compaction.compact_if_needed(handler, "pressure", messages, tools)
            if changed:
                journal_event("context/compacted", {"step": step, "trigger": "pressure"})
            return changed
        except (ContextCompactionError, OpenAIError):
            log.warning("上下文预压缩未完成，将继续原请求；溢出恢复仍可用。")
            return False
    scope.register_cleanup(ctx.on("agent/pre-request", check))
