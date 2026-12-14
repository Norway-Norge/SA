# MCP 与邮件

[返回首页](../README.md) · [插件配置](backend-plugin-profiles.md) · [默认 Profile](../config/profiles/default.yml)

以下命令从仓库根目录执行。入门配置没有加载邮件工具。使用默认 Profile 前，先按下方说明安装并配置邮件服务。若无需邮件，可在自己的配置副本中同时禁用 `send-email` 和 `check-email-operation`，保留邮件相关的 `when: auto` 条件。

## MCP 客户端插件

SA 提供通用的 stdio MCP 客户端插件：可信宿主代码通过 `mcp_client.installer(name, command, args, env=...)` 显式安装，再通过 `ctx.mcpManager.get_client(name)` 获取客户端。`list_tools()` 发现服务端工具，`call_tool(name, arguments)` 发起一次调用；每次调用建立独立子进程和 MCP 会话，不自动重试。卸载插件会注销客户端并等待进行中的调用结束。`ctx.mcpManager.list()` 仅显示非敏感的登记状态，`configured` 不代表连接成功。

这些方法供可信 SA 插件使用；发现的工具不会自动开放给模型。接入具体工具仍须显式注册工具及执行端的参数校验、授权和副作用保护。MCP Server 作为本机子进程运行，持有传入的环境变量，只应配置可信的程序。当前尚不提供通用 HTTP 连接、前端配置、持久连接或自动恢复。

## 邮件 MCP 客户端

仓库的默认 Profile 启用了 `send-email`，装配时需要 Node.js、本地 MCP Server 和 SMTP TLS 账号。受限模式逐封审批发件人、收件人、主题及正文，完全权限模式无需审批。邮件操作记录仍防止同一操作自动重复发送；超时或返回异常时结果标为未知，先检查发件箱，不自动重发。目前只支持纯文本和单个收件人，不支持附件、抄送或 OAuth。

安装社区 [dsh-assembler email-send](https://github.com/TT-Wang/dsh-assembler/tree/main/generated/email-send) MCP Server 的固定版本。安装脚本会增加 TLS 主机名参数，使 SA 可以使用系统 DNS 地址连接，同时继续验证原始 SMTP 域名的证书：

```powershell
./scripts/install_email_mcp.ps1
```

在 `config/profiles/default.yml` 中确认 `send-email` 已启用，并在 `email-mcp-client` 的配置中设置 SMTP 主机和端口；在环境中设置 `SA_EMAIL_SMTP_USER`、`SA_EMAIL_SMTP_PASSWORD` 和 `SA_EMAIL_FROM`，然后重启后端。默认使用安装脚本的路径；可通过同一插件的 `server` 配置指定本地 Server 入口，Server 必须支持 `tlsServername` 参数，否则 SA 拒绝派发。SMTP 主机和 TLS 校验由宿主控制，不接受模型指定。MCP Server 以本地子进程运行并接收 SMTP 凭据，只应使用可信的 Server 和依赖。邮件正文和收件人可能进入本地会话日志；不要把密钥放在邮件参数中。

每次邮件操作有持久的 `operation_id`；SA 在工作区 `.secureagent/operations/` 中保存会话、执行参数哈希和操作状态，同一会话中重复的完全相同参数不会自动重发。可通过 `check_email_operation` 查看本地记录和当前 Web 会话中可找到的邮件工具消息。社区 SMTP Server 不提供按操作 ID 查询投递状态：工具消息只能证明 SA 记录过审批请求，不能证明邮件已发送或投递。发送中断、记录写入失败或结果未知时必须核对服务商发件箱；目前没有自动判定可重试或手动解除重复限制的功能。参数哈希按精确内容计算，不识别略微改写或跨会话的语义重复；删除操作数据库会丢失防重复记录。
