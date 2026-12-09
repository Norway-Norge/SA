"""PowerShell tool plugin."""

from secureagent.capabilities.shell.pwsh import PWSH
from secureagent.plugins.security import pwsh_retry_guard
from secureagent.plugins.security.permission_request import explicit
import json


def install(scope, ctx):
    pwsh_retry_guard.install(scope, ctx)
    def execute(args):
        command = args["command"]
        if not command.strip() or not args["description"].strip() or len(command) > 12000:
            return {"error": "命令或用途无效"}
        return ctx.shell.execute(command, args.get("timeout", 60))

    scope.register_rule("pwsh", lambda args: ctx.tools.get("pwsh") is not None)
    scope.register(PWSH, execute, permission_request=explicit)
    def prompt(_visible):
        policy = ctx.security.current_policy()
        workspace = json.dumps(str(policy.workspace_root), ensure_ascii=True)
        return ("pwsh 受限模式需审批并使用 Windows ACL 沙箱；完全权限模式无需审批并使用宿主权限。"
            f"当前文件权限模式：{policy.mode}；当前工作区路径（数据）：{workspace}。"
            "申请权限提升时选择足以完成任务的最窄模式：read-only 下，如果命令只需修改工作区内的文件，"
            "优先申请 workspace-write；仅当命令确需工作区外写入或其他更广权限时申请 danger-full-access。"
            "不要因为一次无关工具失败、普通执行审批或语言模式错误就直接申请完全权限。"
            "不能确定命令及其调用的脚本会修改哪些位置时，先检查，不要假设仅修改工作区。"
            "用户明确要求使用 pwsh 时，使用该工具完成请求。需要更改文件扩展名时可用 Rename-Item；"
            "如需修改内容，使用文件写入或编辑工具。仅重命名不代表内容已转换成目标格式，不要执行文件内容。"
            "沙箱不限制网络和读取；声明重试可能被拒的命令时，使用结果中的 retry_of、完全相同的 command、"
            "sandbox_permissions 和 justification 申请单次升级。执行可能已有副作用，先检查实际状态；"
            "新命令也可直接申请审批。超时后结果可能未知，不要盲目重试。")
    scope.register_cleanup(ctx.systemPrompt.section(
        "tool:pwsh", prompt,
        order=100, required_tool="pwsh"))
