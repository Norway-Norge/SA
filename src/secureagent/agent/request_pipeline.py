"""Generic pre-request and request-error extension points for model calls."""

from secureagent.security.pre_execute import run_coroutine_sync


def _decision(ctx, event, *args):
    if ctx is None:
        return False
    async def dispatch():
        async def fallback(*_args):
            return False
        return await ctx.waterfall(event, *args, fallback=fallback)
    result = run_coroutine_sync(dispatch)
    if type(result) is not bool:
        raise ValueError("模型请求事件必须返回布尔值")
    return result


def run_model_request(ctx, handler, step, prepare, refresh, send):
    """Execute a model call; a registered error listener may request one retry."""
    for attempt in (1, 2):
        messages, tools = prepare(attempt)
        if attempt == 1 and _decision(ctx, "agent/pre-request", handler, messages, tools, step):
            messages = refresh()
        try:
            return send(messages, tools, attempt)
        except Exception as exc:
            if attempt == 2 or not _decision(ctx, "agent/request-error", handler, exc, attempt, step):
                raise
