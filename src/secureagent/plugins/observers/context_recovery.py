"""Handle provider-confirmed context overflow through the compaction service."""

from openai import BadRequestError
from secureagent.agent.reasoning import journal_event


def _overflow(exc):
    if not isinstance(exc, BadRequestError):
        return False
    code = getattr(exc, "code", None)
    body = getattr(exc, "body", None)
    if not code and isinstance(body, dict):
        error = body.get("error", body)
        code = error.get("code") if isinstance(error, dict) else None
    return code in {"context_length_exceeded", "context_window_exceeded"}


def install(scope, ctx):
    async def recover(handler, error, attempt, step, next_hook):
        if await next_hook():
            return True
        if attempt != 1 or handler is None or not _overflow(error):
            return False
        changed = ctx.compaction.compact_if_needed(handler, "context-overflow", [], [])
        if changed:
            journal_event("context/compacted", {"step": step, "trigger": "context-overflow"})
        return changed
    scope.register_cleanup(ctx.on("agent/request-error", recover))
