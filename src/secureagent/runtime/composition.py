"""Compose one trusted, workspace-scoped SA runtime."""

from pathlib import Path

from cordis_py import Context

from secureagent.security.policy import Policy
from secureagent.security.observations import ObservationStore
from secureagent.security.edit_approvals import EditApprovals
from secureagent.tools.registry import ToolRegistry
from secureagent.capabilities.testing.shell import StatefulTestSandboxes
from secureagent.plugin_runtime.runtime import TrustedPluginRuntime
from secureagent.plugin_runtime.registry import PluginService
from secureagent.services.turn_events import TurnEventService
from secureagent.services.persona_service import PersonaService
from secureagent.services.system_prompt_service import SystemPromptService
from secureagent.capabilities.web.web_service import WebService
from secureagent.capabilities.skills.skill_service import SkillService
from secureagent.capabilities.spill.spill_service import SpillService
from secureagent.capabilities.testing.test_runner_service import TestRunnerService
from secureagent.capabilities.filesystem.file_search_service import FileSearchService
from secureagent.capabilities.filesystem.recycle_service import RecycleService
from secureagent.capabilities.mcp.mcp_manager_service import McpManagerService
from secureagent.services.security_service import SecurityService
from secureagent.runtime.profile import load_profile
from secureagent.runtime.loader import ProfileLoader
from secureagent.services.context_services import TokenMeterService, CompactionService
from secureagent.capabilities.shell.shell_service import ShellService
from secureagent.capabilities.shell.sandbox_service import SandboxService



class RuntimeComposition:
    """Own services, providers and plugin installations for one workspace."""

    def __init__(self, policy: Policy, sandbox_image: str | None = None,
                 *, registry: ToolRegistry | None = None, cache_dir: Path | None = None):
        self._loader = None
        try:
            self._initialize(policy, sandbox_image, registry=registry, cache_dir=cache_dir)
            self._loader.finish()
        except BaseException as exc:
            if self._loader is not None:
                try:
                    self._loader.close()
                except Exception as cleanup:
                    exc.add_note(f"插件回滚失败: {type(cleanup).__name__}")
            raise

    def _initialize(self, policy, sandbox_image, *, registry, cache_dir):
        profile = load_profile()
        self.policy = policy
        self.observations = ObservationStore()
        self.edit_approvals = EditApprovals()
        self.sandbox_image = sandbox_image
        self.sandboxes = StatefulTestSandboxes(policy.workspace, sandbox_image, cache_dir=cache_dir) if sandbox_image else None
        tool_registry = registry if registry is not None else ToolRegistry()
        self.safe_delete = None
        # 为当前工作区创建根上下文，后续服务和插件都装配到这里。
        self.context = Context()
        self.plugin_runtime = TrustedPluginRuntime(tool_registry, policy, context=self.context)
        self.registry = self.plugin_runtime.registry
        # 创建共享服务，并通过各自的 Service 基类挂载到上下文。
        self.turn_events = TurnEventService(self.plugin_runtime.context)
        self.personas = PersonaService(self.plugin_runtime.context)
        self.system_prompt = SystemPromptService(self.plugin_runtime.context)
        self.web = WebService(self.plugin_runtime.context)
        self.skills = SkillService(self.plugin_runtime.context)
        self.spills = SpillService(self.plugin_runtime.context)
        self.test_runner = TestRunnerService(self.plugin_runtime.context)
        self.shell = ShellService(self.plugin_runtime.context)
        self.sandbox = SandboxService(self.plugin_runtime.context)
        self.file_search = FileSearchService(self.plugin_runtime.context)
        self.recycle = RecycleService(self.plugin_runtime.context)
        self.mcp_manager = McpManagerService(self.plugin_runtime.context)
        self.security = SecurityService(self.plugin_runtime.context, lambda: self.policy)
        self.token_meter = TokenMeterService(self.plugin_runtime.context)
        self.compaction = CompactionService(self.plugin_runtime.context)
        self.email_approvals = None
        self.decide_email = None
        self.plugins = ProfileLoader(PluginService(self.plugin_runtime), profile)
        self._loader = self.plugins
        from secureagent.runtime.assembly import assemble_runtime
        assemble_runtime(self, policy, sandbox_image, registry, cache_dir)


    def _invalidate_filesystem_state(self):
        self.observations.invalidate_all()
        self.edit_approvals.invalidate_pending()
        recycle_backend = getattr(self, "recycle_backend", None)
        if recycle_backend is not None:
            recycle_backend.discard_pending()

    @property
    def memory(self):
        """Resolve the optional plugin-owned memory service dynamically."""
        return self.context.get("memory")

    def close(self):
        """Dispose installed plugin contributions in reverse order."""
        self._loader.close()


def create_dispatcher(policy: Policy, sandbox_image: str | None = None,
                      *, registry: ToolRegistry | None = None, cache_dir: Path | None = None):
    """Host entry point: assemble services first, then create the dispatcher."""
    from secureagent.tools.dispatcher import Dispatcher

    runtime = RuntimeComposition(policy, sandbox_image, registry=registry, cache_dir=cache_dir)
    return Dispatcher(policy, runtime=runtime)
