"""Register the user-memory creation tool."""
from secureagent.tools.spec import spec

TOOL = spec("memory_add", "保存对后续会话有持续价值的信息；根据内容选择 user、global 或 project 作用域。", {
    "content": {"type": "string", "description": "要记住的内容"},
    "scope": {"type": "string", "enum": ["user", "global", "project"],
              "description": "user：用户偏好；global：跨项目经验；project：当前工作区的项目约定。默认 user。"},
}, ["content"])

def install(scope, ctx):
    scope.register_rule("memory_add", lambda args: None, writes=True)
    scope.register(TOOL, lambda args: ctx.memory.add(args["content"], args.get("scope", "user")))
    scope.register_cleanup(ctx.systemPrompt.section("tool:memory_add", "根据对话和任务判断哪些信息对后续会话有持续价值，主动使用 memory_add 保存，不依赖固定的触发语句。按内容选择 user、global 或 project 作用域；区分用户陈述、推测和外部来源，不将未经证实的推测写成事实。尊重用户不保存或遗忘的要求。只有工具返回成功才能说已记住；写入被拒绝或失败时如实告知。", order=100, required_tool="memory_add"))
