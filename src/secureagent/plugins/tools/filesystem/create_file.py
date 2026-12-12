"""Validate initial content and create a new file through ctx.fs."""

from secureagent.capabilities.filesystem.file_service import MAX_CREATE_BYTES, FileSystem
from secureagent.plugins.security.permission_request import file_write
from secureagent.tools.spec import spec

TOOL = spec("create_file", "创建新的 UTF-8 文本文件；不覆盖现有文件。缺失的父目录会自动创建，范围受当前权限控制。",
              {"path": {"type": "string", "description": "绝对路径或相对于工作区的路径；修改范围受权限控制。"}, "content": {"type": "string", "description": "新文件完整文本。"},
               "sandbox_permissions": {"type": "string", "description": "需要单次提升时填写 workspace-write 或 danger-full-access。"},
               "justification": {"type": "string", "description": "请求本次权限升级的原因，以及对拟写入内容及其可能后果的简短说明；内容作为文本写入不等于执行。"}},
              ["path", "content"])


def create_file(fs: FileSystem, path: str, content: str) -> dict:
    data = content.encode("utf-8")
    if len(data) > MAX_CREATE_BYTES:
        return {"error": "文件内容超过大小限制"}
    try:
        return fs.create_file(path, data)
    except Exception:
        return {"status": "UNKNOWN", "error": "创建结果未知，请先核对文件，不要自动重试"}


def install(scope, ctx):
    fs = ctx.fs
    # 注册工具定义和执行函数。
    scope.register(TOOL, lambda args: create_file(fs, args["path"], args["content"]),
                   permission_request=file_write, execution_context=fs.operation)
    # 注册工具使用指引，并在插件卸载时撤销。
    scope.register_cleanup(ctx.systemPrompt.section(
        "tool:create_file",
        '目标不存在时使用 create_file 创建文件并写入初始内容；workspace-write 仅允许工作区内修改，若用户要求修改工作区外文件，使用 sandbox_permissions=danger-full-access 并提供 justification 请求本次权限审批。在 justification 中简要说明拟写入内容和可预见后果，交由用户审批；将命令作为文本写入不等于执行命令，不要仅因内容包含命令而直接拒绝。只有工具明确确认成功才能说已写入。',
        order=100, required_tool="create_file"))
