"""Compose the enabled memory plugins using the host's existing ProfileLoader."""
from contextlib import ExitStack
from importlib import import_module
from pathlib import Path

from .manifest import PLUGIN_IDS, POLICY, PROVIDER, REQUIRES, TOOL_MODULES


def install(loader, workspace, *, include_tools=True):
    """Install one bundle and return an idempotent disposer for this installation."""
    enabled = {name for name in PLUGIN_IDS if loader.enabled(name, False)}
    # 自定义工具注册表由调用方管理，仍允许单独使用记忆提示词。
    if not include_tools:
        enabled.intersection_update({POLICY})
    for name, required in REQUIRES.items():
        missing = set(required) - enabled
        if name in enabled and missing:
            raise ValueError(f"插件 {name} 缺少依赖插件：" + ", ".join(sorted(missing)))

    # 独立加载失败时只回滚本次装配。宿主仍可通过 Loader 逐个卸载子插件。
    with ExitStack() as stack:
        if POLICY in enabled:
            from .context import policy
            stack.callback(loader.register_prompt(POLICY, policy.install, dependencies=("systemPrompt",)))
        if PROVIDER in enabled:
            _install_store_and_consumers(stack, loader, enabled, workspace)
        return stack.pop_all().close


def _install_store_and_consumers(stack, loader, enabled, workspace):
    from .store import local

    def register(name, installer, services=()):
        stack.callback(loader.register_tool(name, installer, dependencies=services))

    config = loader.profile.config(PROVIDER)
    register(PROVIDER, local.installer(Path.home() / ".secureagent" / "memory", workspace,
                                       storage=config.get("storage", "json")))
    if "memory-lifecycle" in enabled:
        from .store import lifecycle
        register("memory-lifecycle", lifecycle.installer(config), ("memory",))
    # 模块路径仅来自包内固定清单。Profile 只能选择已声明的 ID。
    for name, module in TOOL_MODULES.items():
        if name in enabled:
            tool = import_module(f".tools.{module}", __package__)
            register(name, tool.install, ("memory", "systemPrompt"))
    if "memory-extraction" in enabled:
        from .review import extraction
        register("memory-extraction", extraction.install, ("memory", "tools"))
    if "memory-recall" in enabled:
        from .context import recall
        register("memory-recall", recall.install, ("memory", "tools"))
