"""Model-facing PowerShell command definition."""

from secureagent.tools.spec import spec

PWSH = spec("pwsh", "运行一次 PowerShell 命令（可能使用 Windows PowerShell 5.1）。每次需用户审批；受限模式使用 Windows ACL 沙箱（部分限制，不限制读取和网络），完全权限使用宿主权限。为支持 UTF-8，命令前会加入编码设置，param、using 和 #requires 须改用脚本文件或适当包装。",
            {"command": {"type": "string", "description": "要执行的 PowerShell 命令。"},
             "description": {"type": "string", "description": "说明命令用途。"},
             "sandbox_permissions": {"type": "string", "enum": ["workspace-write", "danger-full-access"], "description": "需要本次提升权限时请求更宽模式。"},
             "justification": {"type": "string", "description": "请求提升时说明原因。"},
             "timeout": {"type": "integer", "minimum": 1, "maximum": 120, "description": "超时秒数，默认 60。"}},
            ["command", "description"])
