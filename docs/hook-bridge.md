# 外部命令 Hook 桥接

SA 支持显式配置 Claude Code 或 Codex 格式的 `PreToolUse` 命令 Hook。设置宿主环境变量 `SA_CLAUDE_HOOKS_CONFIG` 或 `SA_CODEX_HOOKS_CONFIG` 为配置文件路径，启动 SA 后安装对应独立插件；未设置时不启用，也不自动扫描工作区。相对路径从进程启动目录解析。配置在插件加载时读取一次，修改后须重新装配插件或重启。

配置示例（实际命令应使用可信的本机脚本路径）：

```json
{"PreToolUse": [{"matcher": "write_file", "hooks": [
  {"type": "command", "command": "python /trusted/path/check.py", "timeout": 30}
]}]}
```

也接受外层 `hooks` 包装。`matcher` 是针对 SA 实际工具名的 Python 正则，按配置顺序执行。超时单位为秒，默认 60，最多 600。当前仅支持同步 command 类型和 `PreToolUse`；配置含其他事件或不支持的 Hook 时加载失败，避免静默漏检。命令通过宿主 shell、以会话工作区为当前目录执行；只有可信管理员配置的 Hook 可以启用。Hook 继承宿主环境，可能读取密钥并操作文件、网络；它不受模型工具权限或工作区策略隔离。

Claude 输入包含会话、工作区、工具名、完整工具参数和调用 ID；标准输出的 `hookSpecificOutput.permissionDecision` 支持 `deny` 和 `ask`，`allow` 只继续后续策略，不授予权限。Codex 输入与 DSH 桥接一致仅包含 `tool_input.command`，对非命令类工具无法提供完整参数；标准输出 `decision: block` 拒绝。退出码 2 拒绝，原因取 stderr。多个 Hook 顺序执行，拒绝优先于审批。审批仍经过 SA 通用审批和强制 guard。

与 DSH 不同，SA 在 Hook 命令失败、超时、输出过大或无效 JSON 时拒绝工具调用。超时停止直接启动的 shell，但尚无跨平台进程树清理；输出使用临时文件，读取限制 64 KiB，但子进程运行时的临时文件大小未硬限制。不要依赖 Hook 作为唯一安全边界。当前不支持参数重写、上下文注入、其他 Hook 事件、会话级配置发现、持久审计及完整外部协议；未实测真实 Claude Code/Codex Hook 包或 Windows 各类 shell 退出码传播。
