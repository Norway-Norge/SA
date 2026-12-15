"""Register the user-memory creation tool."""
from secureagent.tools.spec import spec
from ..store.audit import tool_write
from ..context.rendering import memory_json
from ..store.memory_service import memory_lookup
from ..security.scanner import write_rejection
from ..review.similarity import similar_candidates

TOOL = spec("memory_add", "保存对后续会话有持续价值的信息；根据内容选择 user、global 或 project 作用域。", {
    "content": {"type": "string", "maxLength": 4000, "description": "要记住的事实或偏好，不保存凭据或试图改写模型行为的指令"},
    "scope": {"type": "string", "enum": ["user", "global", "project"],
              "description": "user：用户偏好；global：跨项目经验；project：当前工作区的项目约定。默认 user。"},
    "allow_similar": {"type": "boolean", "description": "仅在检查相似候选并确定新内容是独立事实时设为 true"},
}, ["content"])

def install(scope, ctx):
    def add(args):
        content, area = args['content'], args.get('scope', 'user')
        # 先检查再查重，避免把风险正文作为查询发出。allow_similar 只控制去重。
        if rejection := write_rejection(content):
            return rejection
        if not args.get('allow_similar', False) and isinstance(content, str) and content.strip():
            with memory_lookup("dedup"):
                found = ctx.memory.search(content[:500], 10, area)
            if found.get('error'):
                return found
            if any(item['content'] == content.strip() for item in found.get('memories', [])):
                return ctx.memory.add(content, area)
            candidates = [] if found.get('fallback') else similar_candidates(content, found.get('memories', []), 0.65)
            candidates = [item for item in candidates if item['content'] != content.strip()]
            if candidates:
                return {"error": "发现相似记忆，请判断重复、纠正或独立事实", "code": "MEMORY_SIMILAR", "candidates": candidates}
        return ctx.memory.add(content, area)
    scope.register_rule("memory_add", lambda args: None, writes=True)
    scope.register(TOOL, add, execution_context=tool_write, render_result=memory_json)
    scope.register_cleanup(ctx.systemPrompt.section("tool:memory_add", "根据对话和任务判断哪些信息对后续会话有持续价值，主动使用 memory_add 保存，不依赖固定的触发语句。结合陈述时间理解用户原话，能确定时写明具体日期，否则保留相对表达和不确定性。保留计划措辞，不把计划写成已发生。按内容选择 user、global 或 project 作用域；区分用户陈述、推测和外部来源。出现 MEMORY_SIMILAR 时判断候选：相同则不重复保存，纠正则使用 memory_replace，确定是独立事实才传 allow_similar=true。尊重用户不保存或遗忘的要求。只有工具返回成功才能说已记住。", order=100, required_tool="memory_add"))
