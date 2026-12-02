"""Model-facing PowerShell command definition."""

from secureagent.tools.spec import spec

PWSH = spec("pwsh", "运行一次 PowerShell 命令（可能使用 Windows PowerShell 5.1）。受限模式需审批并使用 Windows ACL 沙箱（部分限制，不限制读取和网络）；完全权限模式不请求审批，以宿主权限执行。为支持 UTF-8，命令前会加入编码设置，param、using 和 #requires 须改用脚本文件或适当包装。",
            {"command": {"type": "string", "description": "要执行的 PowerShell 命令。"},
             "description": {"type": "string", "description": "说明命令用途。"},
             "sandbox_permissions": {"type": "string", "enum": ["workspace-write", "danger-full-access"], "description": "仅在确需单次升级时填写，选择足以完成请求的最窄模式：只读模式下若仅需工作区内写入，优先 workspace-write；仅在确需更广权限时选择 danger-full-access。"},
             "justification": {"type": "string", "description": "请求提升时说明原因。"},
             "retry_of": {"type": "string", "description": "声明重试先前被拒绝的调用时填写该调用 ID；命令必须完全一致。"},
             "timeout": {"type": "integer", "minimum": 1, "maximum": 120, "description": "超时秒数，默认 60。"}},
            ["command", "description"])
