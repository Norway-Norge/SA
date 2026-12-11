"""Generic pre-request and request-error extension points for model calls."""

from copy import deepcopy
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


def prepare_model_messages(ctx, messages, user_input, dispatcher):
    """Apply ephemeral context contributions after the request has been prepared."""
    original = deepcopy(messages)
    if ctx is None:
        return original
    async def dispatch():
        async def fallback(*_args):
            return original
        return await ctx.waterfall("agent/prepare-messages", original, user_input, dispatcher, fallback=fallback)
    result = run_coroutine_sync(dispatch)
    if not isinstance(result, list) or any(not isinstance(item, dict) for item in result):
        raise ValueError("模型消息事件返回无效内容")
    return result


def run_model_request(ctx, handler, step, prepare, refresh, send, project=lambda messages: messages):
    """Execute a model call; a registered error listener may request one retry."""
    for attempt in (1, 2):
        messages, tools = prepare(attempt)
        messages = project(messages)
        if attempt == 1 and _decision(ctx, "agent/pre-request", handler, messages, tools, step):
            messages = project(refresh())
        try:
            return send(messages, tools, attempt)
        except Exception as exc:
            if attempt == 2 or not _decision(ctx, "agent/request-error", handler, exc, attempt, step):
                raise
