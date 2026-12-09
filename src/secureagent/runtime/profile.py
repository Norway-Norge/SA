"""Read explicit host-owned plugin profiles without importing arbitrary code."""

import os
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

import yaml


class _UniqueLoader(yaml.SafeLoader):
    pass


def _unique_mapping(loader, node, deep=False):
    mapping = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if not isinstance(key, str) or key in mapping:
            raise ValueError("Profile 包含无效或重复的配置键")
        mapping[key] = loader.construct_object(value_node, deep=deep)
    return mapping


_UniqueLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _unique_mapping)


PLUGIN_IDS = frozenset({
    "tool-authorization", "pwsh-approval", "output-redaction", "base-system", "tool-monitor",
    "sensitive-read-monitor", "sensitive-path-guard", "path-traversal-guard", "hooks-claude-code",
    "hooks-codex", "persona-catgirl", "persona-detective", "persona-demon",
    "sandbox-provider-windows-acl", "shell-provider-pwsh-local", "pwsh", "spill-provider-local",
    "read-spill", "skills-provider-local", "skill", "fs-provider-local", "file-search-provider-local",
    "read-file", "search-files", "glob", "create-file", "write-file", "edit-file",
    "web-search-provider-deepseek", "web-search", "web-fetch-provider-deepseek", "web-fetch",
    "email-authorization", "email-mcp-client", "send-email", "check-email-operation",
    "recycle-authorization", "recycle-provider-local", "safe-delete", "list-recycle-bin", "restore-file",
    "tests-provider-docker", "run-inline-tests", "run-tests",
})


@dataclass(frozen=True)
class Profile:
    plugins: object
    compose: bool = False

    def enabled(self, plugin_id, default=True):
        if plugin_id not in self.plugins:
            if plugin_id not in PLUGIN_IDS:
                return default
            return False if self.compose else default
        value = self.plugins[plugin_id]
        return default if value is None else value


def load_profile(path=None):
    """Read the host default composition or an explicitly selected profile."""
    if path is None:
        path = os.environ.get("SA_PROFILE")
    if not path:
        path = Path(__file__).resolve().parents[3] / "config" / "profiles" / "default.yml"
    target = Path(path).expanduser()
    if not target.is_absolute():
        raise ValueError("SA_PROFILE 必须是绝对路径")
    try:
        if target.stat().st_size > 65536:
            raise ValueError("Profile 不能超过 64 KiB")
        data = yaml.load(target.read_text(encoding="utf-8"), Loader=_UniqueLoader)
    except (OSError, UnicodeError, yaml.YAMLError) as exc:
        raise ValueError("无法读取 Profile") from exc
    if not isinstance(data, dict) or set(data) - {"version", "mode", "plugins"} or type(data.get("version")) is not int or data["version"] != 1:
        raise ValueError("Profile 格式无效：需要 version: 1 和 plugins")
    mode = data.get("mode", "overlay")
    if mode not in ("overlay", "compose"):
        raise ValueError("Profile mode 必须是 overlay 或 compose")
    plugins = data.get("plugins", [])
    if isinstance(plugins, list):
        entries = {}
        for entry in plugins:
            if not isinstance(entry, dict) or set(entry) - {"id", "name", "disabled", "config", "when"}:
                raise ValueError("Profile 插件条目无效")
            plugin_id, name = entry.get("id"), entry.get("name")
            disabled, config = entry.get("disabled", False), entry.get("config", {})
            when = entry.get("when", "always")
            if (not isinstance(plugin_id, str) or not plugin_id or name != plugin_id
                    or type(disabled) is not bool or not isinstance(config, dict) or config
                    or when not in ("always", "auto")):
                raise ValueError("Profile 插件需要相同的 id 和 name；当前不支持插件 config")
            if plugin_id in entries:
                raise ValueError("Profile 插件 ID 重复：" + plugin_id)
            entries[plugin_id] = False if disabled else (None if when == "auto" else True)
        plugins = entries
    elif not isinstance(plugins, dict) or any(not isinstance(key, str) or type(value) is not bool for key, value in plugins.items()):
        raise ValueError("Profile plugins 必须是插件条目列表或布尔映射")
    unknown = set(plugins) - PLUGIN_IDS
    if unknown:
        raise ValueError("Profile 包含未知插件：" + ", ".join(sorted(unknown)))
    if plugins.get("tool-authorization") is False or (mode == "compose" and "tool-authorization" not in plugins):
        raise ValueError("不能关闭强制工具授权插件")
    return Profile(MappingProxyType(dict(plugins)), compose=mode == "compose")
