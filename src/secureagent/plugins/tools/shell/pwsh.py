"""PowerShell tool plugin."""

from secureagent.capabilities.shell.pwsh import PWSH


def install(scope, ctx):
    def execute(args):
        command = args["command"]
        if not command.strip() or not args["description"].strip() or len(command) > 12000:
            return {"error": "命令或用途无效"}
        return ctx.shell.execute(command, args.get("timeout", 60))

    scope.register_rule("pwsh", lambda args: ctx.tools.get("pwsh") is not None)
    scope.register(PWSH, execute)
    scope.register_cleanup(ctx.systemPrompt.section(
        "tool:pwsh", "pwsh 每次需用户审批；受限模式使用 Windows ACL 沙箱，完全权限使用宿主权限。沙箱不限制网络和读取；命令因权限不足被拒时，如任务需要可对同一命令使用 sandbox_permissions 和 justification 请求本次升级。超时后结果可能未知，不要盲目重试。",
        order=100, required_tool="pwsh"))
