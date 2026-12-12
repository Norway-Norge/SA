"""Install the restore_file tool."""

from secureagent.tools.spec import spec

TOOL = spec("restore_file", "恢复当前会话回收区中的文件或目录到原位置；受限模式须审批，完全权限模式无需审批，不覆盖已有目标。",
               {"recycle_id": {"type": "string", "description": "回收记录标识"}}, ["recycle_id"])


def install(scope, ctx):
    operations = ctx.recycle
    scope.register_cleanup(operations.bind_decisions(("restore", "restore_directory"), scope.guard(operations._decide)))

    def execute(args):
        result = operations.propose_restore(args["recycle_id"])
        if result.get("status") == "REVIEW" and ctx.security.standing_mode() == "danger-full-access":
            return operations.decide(result["approval_id"], True)
        return result

    # 注册工具定义和执行函数。
    scope.register(TOOL, execute, execution_context=operations.operation)
    # 注册工具使用指引，并在插件卸载时撤销。
    scope.register_cleanup(ctx.systemPrompt.section(
        "tool:restore_file",
        'restore_file 返回 REVIEW 时尚未执行，应提醒用户审批，不要重复申请；只有明确确认成功后才能声称恢复完成。',
        order=100, required_tool="restore_file"))
