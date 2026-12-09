"""Request one-shot approval for PowerShell in restricted modes."""

from secureagent.security.pre_execute import DecisionKind, PreExecuteDecision


def install(scope, ctx):
    async def require_approval(call, next_):
        decision = await next_()
        if call.name != "pwsh" or call.permission_mode == "danger-full-access":
            return decision
        if decision.kind not in (DecisionKind.ALLOW, DecisionKind.ASK):
            return decision
        requested = call.arguments.get("sandbox_permissions")
        mode = requested or call.permission_mode
        reason = ("PowerShell 将以宿主进程权限执行，请审查本次命令。" if mode == "danger-full-access"
                  else f"PowerShell 将使用 {mode} Windows ACL 沙箱（部分限制，不限制网络和读取）；请审查本次命令。")
        if decision.kind == DecisionKind.ASK and decision.reason:
            reason = f"{reason}；{decision.reason}"
        return PreExecuteDecision(DecisionKind.ASK, reason)

    ctx.on("tools/pre-execute", require_approval)
