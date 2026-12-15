"""Register a compare-and-replace memory correction tool."""
from secureagent.tools.spec import spec
from ..store.audit import tool_write

TOOL = spec("memory_replace", "修正已检索的记忆；只有旧内容仍与 expected_content 一致时才替换。", {
    "id": {"type": "string", "description": "memory_search 返回的记忆 ID"},
    "expected_content": {"type": "string", "description": "刚检索到的完整旧内容"},
    "content": {"type": "string", "description": "修正后的完整内容"},
}, ["id", "expected_content", "content"])


def install(scope, ctx):
    scope.register_rule("memory_replace", lambda args: None, writes=True)
    scope.register(TOOL, lambda args: ctx.memory.replace(args["id"], args["expected_content"], args["content"]),
                   execution_context=tool_write)
    scope.register_cleanup(ctx.systemPrompt.section("tool:memory_replace", "用户纠正已保存的信息时，先搜索并确认具体旧记忆，再使用 memory_replace 更新；相似不代表矛盾，禁止仅凭相似度覆盖。旧内容变化时重新检索。", order=100, required_tool="memory_replace"))
