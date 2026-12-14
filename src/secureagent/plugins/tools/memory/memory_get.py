"""Register an explicit memory detail lookup, including replaced history."""
from secureagent.tools.spec import spec
from secureagent.capabilities.memory.context import memory_json

TOOL = spec('memory_get', '按 ID 查看记忆详情，包括是否已替代及其后继 ID。', {
    'id': {'type': 'string', 'description': '记忆 ID'},
}, ['id'])


def install(scope, ctx):
    scope.register_rule('memory_get', lambda args: None)
    scope.register(TOOL, lambda args: ctx.memory.get(args['id']), render_result=memory_json)
    scope.register_cleanup(ctx.systemPrompt.section('tool:memory_get',
        '需要核查某条记忆或其被替代关系时使用 memory_get；已替代内容是历史信息。',
        order=100, required_tool='memory_get'))
