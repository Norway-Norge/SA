"""Profile IDs, plugin dependencies and configuration owned by the memory bundle."""

PROVIDER = "memory-provider-local"
POLICY = "memory-policy"
TOOL_MODULES = {
    "memory-add": "memory_add",
    "memory-search": "memory_search",
    "memory-forget": "memory_forget",
    "memory-replace": "memory_replace",
    "memory-supersede": "memory_supersede",
    "memory-get": "memory_get",
}
REQUIRES = {
    "memory-lifecycle": (PROVIDER,),
    **{name: (PROVIDER,) for name in TOOL_MODULES},
    "memory-extraction": (PROVIDER, "memory-add"),
    "memory-recall": (PROVIDER, "memory-search"),
}
PLUGIN_IDS = frozenset((PROVIDER, POLICY, *REQUIRES))
CONFIG = {"storage": str, "entriesCap": int, "auditCap": int, "decayDays": int}


def validate_config(config):
    if config.get("storage", "json") not in {"json", "sqlite"}:
        raise ValueError("记忆 storage 必须是 json 或 sqlite")
    for key in ("entriesCap", "auditCap", "decayDays"):
        if not 1 <= config.get(key, 1) <= 2**63 - 1:
            raise ValueError(f"记忆 {key} 必须为正整数且在 SQLite 整数范围内")
