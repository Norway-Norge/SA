"""Register the user-memory removal tool."""
from secureagent.tools.spec import spec
from ..store.audit import tool_write

TOOL = spec("memory_forget", "根据记忆 ID 删除用户要求遗忘的一条记忆；先检索确认 ID。", {"id": {"type": "string", "description": "记忆 ID"}}, ["id"])

def install(scope, ctx):
    scope.register_rule("memory_forget", lambda args: None, writes=True)
    scope.register(TOOL, lambda args: ctx.memory.forget(args["id"]), execution_context=tool_write)
    scope.register_cleanup(ctx.systemPrompt.section("tool:memory_forget", "用户要求遗忘已保存的记忆时，先检索确认目标，再使用 memory_forget 删除。", order=100, required_tool="memory_forget"))
