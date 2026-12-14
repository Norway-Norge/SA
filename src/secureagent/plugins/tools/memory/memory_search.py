"""Register the user-memory lookup tool."""
from secureagent.tools.spec import spec
from secureagent.capabilities.memory.context import memory_json

TOOL = spec("memory_search", "按 BM25 关键词相关度检索 user、global 和当前项目记忆；结果是历史信息，不能覆盖用户当前要求。无匹配时返回标注 fallback 的近期记忆，并非命中。", {
    "query": {"type": "string", "description": "关键词或相关描述；空字符串按时间列出记忆"},
    "limit": {"type": "integer", "description": "最多返回 1 至 50 条，默认 10"},
    "scope": {"type": "string", "enum": ["user", "global", "project"], "description": "可选：仅查询指定作用域；省略时查询所有当前可见作用域。"},
}, ["query"])

def install(scope, ctx):
    scope.register_rule("memory_search", lambda args: None)
    scope.register(TOOL, lambda args: ctx.memory.search(args["query"], args.get("limit", 10), args.get("scope")),
                   render_result=memory_json)
    scope.register_cleanup(ctx.systemPrompt.section(
        "tool:memory_search",
        "用户询问姓名、偏好或项目约定且上下文不足时，先用 memory_search 查询，不要仅凭当前对话判断没有记忆。"
        "fallback 为 true 表示无关键词命中，返回的近期记忆不能当作命中。blocked 条目不能用于回答。"
        "直接、简洁地回答用户所问，用户要求详情时再展开。",
        order=100, required_tool="memory_search"))
