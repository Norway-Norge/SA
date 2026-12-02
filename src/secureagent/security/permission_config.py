"""User-controlled permission mode shared by CLI and Web runtimes."""

import json
import os
import tempfile
from pathlib import Path

from .policy import SANDBOX_MODES


def config_path() -> Path:
    return Path.home() / ".secureagent" / "permissions.json"


def read_mode() -> str:
    path = config_path()
    if not path.exists():
        # Preserve existing installations until a dedicated configuration is saved.
        mode = os.environ.get("SA_SANDBOX_MODE", "workspace-write")
    else:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            mode = data.get("mode") if isinstance(data, dict) else None
        except (OSError, ValueError) as exc:
            raise ValueError("无法读取权限配置文件") from exc
    if not isinstance(mode, str) or mode not in SANDBOX_MODES:
        raise ValueError("权限配置中的模式无效")
    return mode


def write_mode(mode: str) -> None:
    if mode not in SANDBOX_MODES:
        raise ValueError("权限模式无效")
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         prefix="permissions-", suffix=".tmp", delete=False) as f:
            temp_path = Path(f.name)
            json.dump({"mode": mode}, f, ensure_ascii=False, indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp_path, path)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
