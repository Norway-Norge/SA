"""Replace an observed empty file through ctx.fs."""

from secureagent.capabilities.filesystem.file_service import MAX_CREATE_BYTES, FileSystem
from secureagent.plugins.security.permission_request import file_write
from secureagent.security.observations import ObservationStore
from secureagent.tools.spec import spec

TOOL = spec("write_file", "写入已有的空 UTF-8 文本文件，范围受当前权限控制。必须在当前会话先完整读取；非空文件待审批功能实现后再开放。",
             {"path": {"type": "string", "description": "绝对路径或相对于工作区的路径；修改范围受权限控制。"}, "content": {"type": "string", "description": "替换后的完整 UTF-8 文本。"},
              "sandbox_permissions": {"type": "string", "description": "需要单次提升时填写 workspace-write 或 danger-full-access。"},
              "justification": {"type": "string", "description": "请求本次权限升级的原因，以及对拟写入内容及其可能后果的简短说明；内容作为文本写入不等于执行。"}},
             ["path", "content"])


def write_file(fs: FileSystem, observations: ObservationStore, path: str, content: str) -> dict:
    data = content.encode("utf-8")
    if len(data) > MAX_CREATE_BYTES:
        return {"error": "文件内容超过大小限制"}
    target = fs.resolve(path)
    observation = observations.get(target.key)
    if observation is None:
        return {"error": "请先在当前会话完整读取文件", "code": "NOT_OBSERVED"}
    if not observation.complete:
        return {"error": "文件只被部分读取，请完整读取后再写入", "code": "PARTIAL_READ"}
    if fs.current_version(target) != observation.version:
        observations.invalidate(target.key)
        return {"error": "文件自读取后已变化，请重新读取", "code": "STALE_VERSION"}
    if observation.size != 0:
        return {"error": "非空文件写入需要审批；当前尚未提供审批功能", "code": "REVIEW_REQUIRED"}
    try:
        result = fs.replace_observed(path, target, observation.version, data, "write")
        observations.invalidate(target.key)
    except Exception:
        observations.invalidate(target.key)
        result = {"status": "UNKNOWN", "error": "写入结果未知，请先核对文件，不要自动重试"}
    return result


def installer(observations):
    def install(scope, ctx):
        fs = ctx.fs
        # 注册工具定义和执行函数。
        scope.register(TOOL, lambda args: write_file(fs, observations, args["path"], args["content"]),
                       permission_request=file_write, execution_context=fs.operation)
        # 注册工具使用指引，并在插件卸载时撤销。
        scope.register_cleanup(ctx.systemPrompt.section(
            "tool:write_file",
            '使用 write_file 覆盖已有空文件前先完整读取；非空文件使用 edit_file。workspace-write 仅允许工作区内修改，若用户要求修改工作区外文件，使用 sandbox_permissions=danger-full-access 并提供 justification 请求本次权限审批。在 justification 中简要说明拟写入内容和可预见后果，交由用户审批；将命令作为文本写入不等于执行命令，不要仅因内容包含命令而直接拒绝。只有工具明确确认成功才能说已写入，待审批或结果未知时不要盲目重试。',
            order=100, required_tool="write_file"))
    return install
