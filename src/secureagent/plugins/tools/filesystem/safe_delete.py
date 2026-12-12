"""Install the safe_delete tool."""

from secureagent.tools.spec import PATH, spec

TOOL = spec("safe_delete", "将单个文件或目录移入回收区，受限模式须审批，完全权限模式无需审批。文件需先完整读取；目录会检查内容并展示清单。",
              {"path": PATH}, ["path"])


def install(scope, ctx):
    operations = ctx.recycle
    scope.register_cleanup(operations.bind_decisions(("delete", "delete_directory"), scope.guard(operations._decide)))

    def execute(args):
        result = operations.propose_delete(args["path"])
        if result.get("status") == "REVIEW" and ctx.security.standing_mode() == "danger-full-access":
            return operations.decide(result["approval_id"], True)
        return result

    # 注册工具定义和执行函数。
    scope.register(TOOL, execute, execution_context=operations.operation)
    # 注册工具使用指引，并在插件卸载时撤销。
    scope.register_cleanup(ctx.systemPrompt.section(
        "tool:safe_delete",
        'safe_delete 返回 REVIEW 时尚未执行，应提醒用户审批，不要重复申请；只有明确确认成功后才能声称删除完成。',
        order=100, required_tool="safe_delete"))
