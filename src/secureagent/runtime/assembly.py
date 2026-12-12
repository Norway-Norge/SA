"""Install the host plugin composition for one runtime."""

from pathlib import Path
import os
import shutil

from secureagent.capabilities.filesystem.filesystem_service import FileSystemService
from secureagent.capabilities.mcp.email_mcp import EmailMcpClient
from secureagent.plugins.tools.filesystem import (read_file, search_files, glob, create_file, write_file,
    edit_file, safe_delete, list_recycle_bin, restore_file)
from secureagent.plugins.tools.spill import read_spill
from secureagent.plugins.tools.skills import skill
from secureagent.plugins.tools.memory import memory_add, memory_search, memory_forget, memory_replace, memory_supersede, memory_get
from secureagent.plugins.providers.memory import local as local_memory
from secureagent.plugins.observers import memory_extraction, memory_lifecycle, memory_recall
from secureagent.plugins.tools.web import web_search, web_fetch
from secureagent.plugins.tools.testing import run_tests, run_inline_tests
from secureagent.plugins.tools.email import send_email, check_email_operation
from secureagent.plugins.tools.shell import pwsh
from secureagent.plugins.security import tool_authorization, recycle_authorization, email_authorization, output_redaction, pwsh_approval
from secureagent.plugins.mcp import client as mcp_client
from secureagent.plugins.providers.web import deepseek_search, deepseek_fetch
from secureagent.plugins.providers.skills import local_skills
from secureagent.plugins.providers.spill import local_spill
from secureagent.plugins.providers.filesystem import local_filesystem, local_file_search, local_recycle
from secureagent.plugins.providers.testing import docker_tests
from secureagent.plugins.providers.shell import local_pwsh, windows_acl
from secureagent.runtime.bootstrap import install_default_plugins
from secureagent.runtime.filesystem_composition import FileSystemComposition
from secureagent.security.email_operations import EmailOperationStore
from secureagent.workspaces import workspace_storage


def assemble_runtime(self, policy, sandbox_image, registry, cache_dir):
    # 宿主级人格提示词在装配时贡献到提示词服务。
    self.system_prompt.section("persona", lambda _: (self.personas.current() or (None, ""))[1], order=1000)
    self.plugins.register_tool("tool-authorization", tool_authorization.install,
                               dependencies=("tools", "security"))
    self.plugins.register_tool("pwsh-approval", pwsh_approval.install, dependencies=("tools",))
    # 宿主可选择不装配输出脱敏插件；默认保留现有行为。
    if self.plugins.enabled("output-redaction", True):
        self.plugins.register_tool("output-redaction", output_redaction.install, dependencies=("tools",))
    # 显式安装默认提示词和工具监控插件。
    install_default_plugins(self.plugins)
    self.unload_safe_delete = None
    self.unload_file_tools = None
    self._decide_edit = lambda approval_id, approve: {"code": "INVALID_APPROVAL", "error": "编辑工具未安装"}
    # 自定义注册表由调用方管理；默认路径装配内置 Provider 和工具。
    if registry is None:
        # PowerShell 受限模式使用独立的 Windows ACL provider。
        pwsh_executable = local_pwsh.resolve_powershell()
        if pwsh_executable:
            self.plugins.register_tool("sandbox-provider-windows-acl", windows_acl.install, dependencies=("sandbox",))
            self.plugins.register_tool("shell-provider-pwsh-local", local_pwsh.installer(pwsh_executable, policy.workspace.root, self._invalidate_filesystem_state, lambda: self.policy.resolve()), dependencies=("shell", "sandbox"))
            self.plugins.register_tool("pwsh", pwsh.install, dependencies=("shell", "tools", "systemPrompt", "security"))
        self.plugins.register_tool("spill-provider-local", local_spill.installer(policy.workspace), dependencies=("spillStore",))
        self.plugins.register_tool("read-spill", read_spill.install, dependencies=("spillStore", "systemPrompt"))
        self.plugins.register_tool("skills-provider-local", local_skills.installer(policy.workspace), dependencies=("skills",))
        self.plugins.register_tool("skill", skill.install, dependencies=("skills", "systemPrompt"))
        # 用户记忆跨工作区保存在当前操作系统用户目录，工具和存储分别装配。
        memory_consumers = ("memory-add", "memory-search", "memory-forget", "memory-replace", "memory-supersede", "memory-get", "memory-extraction", "memory-recall", "memory-lifecycle")
        if not self.plugins.enabled("memory-provider-local", False) and any(
                self.plugins.enabled(name, False) for name in memory_consumers):
            raise ValueError("记忆插件缺少 memory-provider-local 依赖")
        if self.plugins.enabled("memory-provider-local", False):
            memory_config = self.plugins.profile.config("memory-provider-local")
            self.plugins.register_tool("memory-provider-local", local_memory.installer(
                Path.home() / ".secureagent" / "memory", policy.workspace.root,
                storage=memory_config.get("storage", "json")))
            if self.plugins.enabled("memory-lifecycle", False):
                self.plugins.register_tool("memory-lifecycle", memory_lifecycle.installer(memory_config),
                                           dependencies=("memory",))
        for name, module in (("memory-add", memory_add), ("memory-search", memory_search),
                             ("memory-forget", memory_forget), ("memory-replace", memory_replace),
                             ("memory-supersede", memory_supersede), ("memory-get", memory_get)):
            if self.plugins.enabled(name, False):
                self.plugins.register_tool(name, module.install, dependencies=("memory", "systemPrompt"))
        if self.plugins.enabled("memory-extraction", False):
            self.plugins.register_tool("memory-extraction", memory_extraction.install, dependencies=("memory", "tools"))
        if self.plugins.enabled("memory-recall", False):
            self.plugins.register_tool("memory-recall", memory_recall.install, dependencies=("memory", "tools"))
        # 创建文件系统服务并通过可信插件配置安装当前 Provider。
        self.file_system_service = FileSystemService(self.plugin_runtime.context, policy.workspace,
                                                     on_change=self._invalidate_filesystem_state,
                                                     get_policy=lambda: self.policy)
        self.recycle.file_system = self.file_system_service
        self.filesystem_plugins = FileSystemComposition(self.plugins, self.file_system_service)
        self.filesystem_plugins.register_factory("fs-provider-local", local_filesystem.installer(policy.workspace))
        self.filesystem_plugins.reload("fs-provider-local")
        self.plugins.register_tool("file-search-provider-local", local_file_search.installer(policy.workspace), dependencies=("fileSearch",))
        # 分别安装文件工具，依赖声明控制其需要的服务。
        file_plugins = [
            ("read-file", read_file.installer(self.observations), ("fs", "systemPrompt")),
            ("search-files", search_files.install, ("fileSearch", "spillStore", "systemPrompt")),
            ("glob", glob.install, ("fileSearch", "spillStore", "systemPrompt")),
            ("create-file", create_file.install, ("fs", "systemPrompt")),
            ("write-file", write_file.installer(self.observations), ("fs", "systemPrompt")),
            ("edit-file", edit_file.installer(policy, self.observations, lambda: self.edit_approvals,
                lambda: self.policy, lambda decide: setattr(self, "_decide_edit", decide)), ("fs", "systemPrompt", "security")),
        ]
        file_disposers = []
        try:
            for plugin_name, install, dependencies in file_plugins:
                file_disposers.append(self.plugins.register_tool(plugin_name, install, dependencies=dependencies))
        except BaseException:
            for dispose in reversed(file_disposers):
                dispose()
            raise
        def unload_file_tools():
            for dispose in reversed(file_disposers):
                dispose()
        self.unload_file_tools = unload_file_tools
        # 联网功能按开关分别装配 Provider 和工具。
        if self.plugins.enabled("web-search", False):
            self.plugins.register_tool("web-search-provider-deepseek", deepseek_search.install, dependencies=("web",))
            self.plugins.register_tool("web-search", web_search.install, dependencies=("web", "systemPrompt"))
        if self.plugins.enabled("web-fetch", False):
            self.plugins.register_tool("web-fetch-provider-deepseek", deepseek_fetch.install, dependencies=("web",))
            self.plugins.register_tool("web-fetch", web_fetch.install, dependencies=("web", "systemPrompt"))
        # 显式启用时才安装社区邮件 MCP 客户端；凭据不由模型提供。
        if self.plugins.enabled("send-email", False):
            node = shutil.which("node")
            email_config = self.plugins.profile.config("email-mcp-client")
            server = email_config.get("server") or str(
                Path(__file__).resolve().parents[3] / ".secureagent" / "mcp" / "email-send" / "index.js")
            host = email_config.get("host", "").strip()
            user = os.environ.get("SA_EMAIL_SMTP_USER", "").strip()
            password = os.environ.get("SA_EMAIL_SMTP_PASSWORD", "")
            sender = os.environ.get("SA_EMAIL_FROM", "").strip()
            try:
                port = email_config.get("port", 465)
            except ValueError as exc:
                raise ValueError("邮件 SMTP 端口无效") from exc
            if not node or not Path(server).is_file() or not host or not user or not password or not sender or not 1 <= port <= 65535:
                raise ValueError("邮件 MCP Server、Node 或 SMTP 配置不完整")
            self.plugins.register_tool("email-authorization", email_authorization.install, dependencies=("tools",))
            dispose_client = self.plugins.register_tool("email-mcp-client", mcp_client.installer(
                "email", node, [server], env={"SMTP_HOST": host, "SMTP_PORT": str(port),
                "SMTP_SECURE": "true", "SMTP_USER": user, "SMTP_PASS": password}),
                dependencies=("mcpManager",))
            try:
                client = EmailMcpClient(node, server, host, port, user, password, sender,
                                        mcp_client=self.mcp_manager.get_client("email"))
                operations = EmailOperationStore(workspace_storage(policy.workspace.root, "operations"))
                self.email_approvals = send_email.EmailApprovals(client, lambda: self.policy, operations,
                    authorize=self.security.reauthorize)
                dispose_email = self.plugins.register_tool("send-email", send_email.installer(
                    self.email_approvals, dispose_client,
                    lambda callback: setattr(self, "decide_email", callback)), dependencies=("systemPrompt",))
            except BaseException:
                dispose_client()
                raise
            try:
                self.plugins.register_tool("check-email-operation", check_email_operation.installer(
                    self.email_approvals), dependencies=("systemPrompt",))
            except BaseException:
                dispose_email()
                raise
        # 回收功能的 Provider 与工具插件分别注册。
        self.recycle_backend = local_recycle.SafeDeleteOperations(policy, self.observations, authorize=self.security.reauthorize)
        self.plugins.register_tool("recycle-authorization", recycle_authorization.installer(
            policy.workspace), dependencies=("tools",))
        self.plugins.register_tool("recycle-provider-local", local_recycle.installer(self.recycle_backend), dependencies=("recycle",))
        self.safe_delete = self.recycle
        recycle_plugins = (("safe-delete", safe_delete), ("list-recycle-bin", list_recycle_bin),
                           ("restore-file", restore_file))
        recycle_disposers = []
        try:
            for plugin_name, module in recycle_plugins:
                recycle_disposers.append(self.plugins.register_tool(plugin_name, module.install, dependencies=("recycle", "systemPrompt", "security")))
        except BaseException:
            for dispose in reversed(recycle_disposers):
                dispose()
            raise
        def unload_safe_delete():
            for dispose in reversed(recycle_disposers):
                dispose()
        self.unload_safe_delete = unload_safe_delete
        # 仅配置测试镜像时安装容器测试 Provider 和工具。
        if sandbox_image:
            self.plugins.register_tool("tests-provider-docker", docker_tests.installer(
                policy.workspace, sandbox_image, self.sandboxes), dependencies=("testRunner",))
            self.plugins.register_tool("run-inline-tests", run_inline_tests.install, dependencies=("testRunner", "systemPrompt"))
            self.plugins.register_tool("run-tests", run_tests.install, dependencies=("testRunner", "systemPrompt"))
