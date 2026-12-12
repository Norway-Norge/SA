"""Install the list_recycle_bin tool."""

from secureagent.tools.spec import spec

TOOL = spec("list_recycle_bin", "列出当前会话移入回收区的文件、目录及其状态。", {}, [])


def install(scope, ctx):
    operations = ctx.recycle
    # 注册工具定义和执行函数。
    scope.register(TOOL, lambda args: operations.list_items())
    # 注册工具使用指引，并在插件卸载时撤销。
    scope.register_cleanup(ctx.systemPrompt.section(
        "tool:list_recycle_bin",
        '需要查看可恢复的回收项目时使用 list_recycle_bin；列出的项目不表示已经恢复。',
        order=100, required_tool="list_recycle_bin"))
