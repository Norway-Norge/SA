"""Register an atomic old-to-new memory supersession tool."""
from secureagent.tools.spec import spec
from ..store.audit import tool_write

TOOL = spec('memory_supersede', '仅当新事实明确取代旧事实时，保留旧记忆并标记已替代，同时建立新记忆。', {
    'id': {'type': 'string', 'description': '要被替代的旧记忆 ID'},
    'expected_content': {'type': 'string', 'description': '刚查询到的完整旧记忆内容'},
    'content': {'type': 'string', 'description': '替代旧记忆的完整新事实'},
}, ['id', 'expected_content', 'content'])


def install(scope, ctx):
    scope.register_rule('memory_supersede', lambda args: None, writes=True)
    scope.register(TOOL, lambda args: ctx.memory.supersede(args['id'], args['expected_content'], args['content']),
                   execution_context=tool_write)
    scope.register_cleanup(ctx.systemPrompt.section('tool:memory_supersede',
        '仅在用户明确纠正事实或新事实确定使旧事实失效时使用 memory_supersede，保留关联历史；未来计划不自动使当前事实失效。',
        order=100, required_tool='memory_supersede'))
