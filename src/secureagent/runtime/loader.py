"""Install declared built-in plugins and unwind this composition on failure."""

REQUIRES = {
    "memory-lifecycle": ("memory-provider-local",),
    "memory-add": ("memory-provider-local",), "memory-search": ("memory-provider-local",),
    "memory-forget": ("memory-provider-local",),
    "memory-replace": ("memory-provider-local",),
    "memory-supersede": ("memory-provider-local",), "memory-get": ("memory-provider-local",),
    "memory-extraction": ("memory-provider-local", "memory-add"),
    "memory-recall": ("memory-provider-local", "memory-search"),
    "read-file": ("fs-provider-local",), "create-file": ("fs-provider-local",),
    "write-file": ("fs-provider-local",), "edit-file": ("fs-provider-local",),
    "search-files": ("file-search-provider-local",), "glob": ("file-search-provider-local",),
    "read-spill": ("spill-provider-local",), "skill": ("skills-provider-local",),
    "web-search": ("web-search-provider-deepseek",), "web-fetch": ("web-fetch-provider-deepseek",),
    "pwsh": ("shell-provider-pwsh-local", "sandbox-provider-windows-acl"),
    "send-email": ("email-authorization", "email-mcp-client"),
    "check-email-operation": ("send-email",),
    "safe-delete": ("fs-provider-local", "recycle-authorization", "recycle-provider-local"),
    "restore-file": ("fs-provider-local", "recycle-authorization", "recycle-provider-local"),
    "list-recycle-bin": ("recycle-provider-local",),
    "run-tests": ("tests-provider-docker",), "run-inline-tests": ("tests-provider-docker",),
}


class ProfileLoader:
    def __init__(self, plugins, profile):
        self._plugins = plugins
        self.profile = profile
        self._disposers = []

    def enabled(self, name, default=True):
        return self.profile.enabled(name, default)

    def _register(self, category, name, install, *, dependencies=()):
        if not self.enabled(name):
            return lambda: None
        register = getattr(self._plugins, "register_" + category)
        kwargs = {"dependencies": dependencies}
        if category == "tool" and name.startswith("memory-"):
            kwargs["plugin_dependencies"] = REQUIRES.get(name, ())
        dispose = register(name, install, **kwargs)
        self._disposers.append(dispose)
        return dispose

    def register_tool(self, name, install, *, dependencies=()):
        return self._register("tool", name, install, dependencies=dependencies)

    def register_prompt(self, name, install, *, dependencies=()):
        return self._register("prompt", name, install, dependencies=dependencies)

    def register(self, name, install, *, dependencies=()):
        return self.register_tool(name, install, dependencies=dependencies)

    def names(self, category=None):
        return self._plugins.names(category)

    def unload(self, name):
        return self._plugins.unload(name)

    @property
    def runtime(self):
        return self._plugins.runtime

    def finish(self):
        installed = set(self.names())
        missing = sorted(name for name, enabled in self.profile.plugins.items() if enabled is True and name not in installed)
        if missing:
            raise ValueError("Profile 插件不可用或缺少启动条件：" + ", ".join(missing))
        for name in sorted(installed):
            missing_dependencies = set(REQUIRES.get(name, ())) - installed
            if missing_dependencies:
                raise ValueError(f"插件 {name} 缺少依赖插件：" + ", ".join(sorted(missing_dependencies)))

    def close(self):
        errors = []
        for dispose in reversed(self._disposers):
            try:
                dispose()
            except Exception as exc:
                errors.append(exc)
        self._disposers.clear()
        if errors:
            raise ExceptionGroup("插件卸载失败", errors)
