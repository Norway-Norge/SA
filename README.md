# SecureAgent Harness

SA 是一个基于 LangGraph 的安全增强型 Agent，支持模型工具调用、执行端权限检查和 Docker 隔离测试。

## 环境与安装

需要 Python 3.12+、[uv](https://docs.astral.sh/uv/) 和支持 Chat Completions、Tool Calling 的模型服务。Web 界面需要 Node.js；隔离测试需要 Docker。

```powershell
uv sync
Copy-Item .env.example .env
```

Windows 的 PowerShell 受限执行需要 Node.js 和单独安装 ACL runner 依赖：

```powershell
npm ci --prefix sandbox --ignore-scripts
```

`pwsh` 在 `read-only` 和 `workspace-write` 模式下经固定版本的 DSH Windows ACL runner 执行；无 Node 或 runner 时拒绝执行，不退回宿主权限。受限模式的调用需通用审批，也可通过 `sandbox_permissions` 和 `justification` 请求本次更宽模式。`danger-full-access` 使用宿主权限且不请求审批。Windows ACL 限制为部分执行，不限制读取与网络，并存在硬链接及已有 ACL 边界；runner 会变更工作区 ACL 和完整性标签，其工作区授权可能在执行后保留。`workspace-write` 使用系统临时目录建立私有子目录；临时目录不能位于工作区内。实际目标程序可能产生副作用，沙箱初始化、进程中断或清理失败时结果可能未知，不自动重试。

`pwsh` 的受限执行结果包含 `sandbox.mode`、`denied` 和 `enforcement`；非零退出时匹配已知 stderr 权限错误会提示可能被沙箱拒绝及单次升级。匹配是启发式的，可能误报或漏报，`denied: false` 只表示未识别，不证明未被拒绝；命令可能已有部分效果，升级或重试前应检查实际状态。超时、结果未收齐或 runner 故障不会生成拒绝升级提示。

`pwsh` 的模型提示包含当前模式和工作区，并要求升级时选择足以完成任务的最窄模式：只需写工作区时优先 `workspace-write`。这是一项模型指引，SA 不会通过解析任意 PowerShell 强制推断最低权限，也不会静默改写模型请求的模式；直接申请完全权限仍需用户审批。

当符合条件的 `pwsh` 结果包含 `retry_of` 时，模型可携带该调用 ID、完全相同的 `command`、更宽的 `sandbox_permissions` 和 `justification` 申请单次升级。SA 在审批前比较服务端保存的命令 SHA-256、会话、工作区及原权限模式；审批后 guard 再次检查并单次消费记录。记录仅在当前运行时内存保存 10 分钟，重启、卸载、过期或已使用后不可重试；哈希只比较文本，不保证相同副作用。直接申请新的升级仍可使用原有审批流程，未携带 `retry_of` 不做跨调用比较。

在 `.env` 中填写：

```dotenv
SA_API_KEY=你的模型密钥
SA_MODEL=你的模型名称
SA_BASE_URL=模型服务地址
SA_WORKSPACE=G:/你的工作区
```

## 运行

```powershell
# CLI：使用 .env 中的 SA_WORKSPACE
uv run python main.py

# 也可以显式选择工作区，优先于 SA_WORKSPACE
uv run python main.py --workspace G:\你的工作区

# Web 后端
uv run python main_web.py
```

在另一终端启动 Web 前端：

```powershell
cd frontend
npm ci
npm run dev
```

前端开发服务器默认使用 `http://127.0.0.1:5500/`；如该端口不可用，Vite 会尝试其他端口，请以终端输出为准。

本地 API 默认不提供用户认证，请勿暴露给不受信任的网络。

## 工具调用前置策略

可信插件可使用 Cordis 的 `ctx.on("tools/pre-execute", hook)` 注册前置策略，支持异步监听器和 `prepend=True`，插件卸载时自动注销。监听器可调用并 `await next_hook()` 委托下一个监听器，或返回 `PreExecuteDecision`，其 `DecisionKind` 为 `ALLOW`、`DENY`、`ASK` 或 `CANCEL`。例如：

```python
from secureagent.security.pre_execute import DecisionKind, PreExecuteDecision

def install(scope, ctx):
    async def check(call, next_hook):
        if call.name == "some_tool":
            return PreExecuteDecision(DecisionKind.DENY, "该操作未获授权")
        return await next_hook()
    ctx.on("tools/pre-execute", check)
```

已有 `scope.register_pre_execute(hook)` 同步接口继续支持，作为 Cordis 事件链的末端，按其自身注册顺序执行，不能与 `ctx.on` 监听器交错排序。这是可重排的 waterfall：监听器可以直接返回或改写下游决策。最终允许后须通过独立安全插件注册的强制授权和单调守卫；任一守卫拒绝即停止，强制授权插件缺失时默认拒绝。可信插件可通过 `scope.register_guard(handler)` 注册随插件卸载的守卫；守卫返回 `None` 表示不拒绝，返回非空字符串表示拒绝。调用参数是只读快照，策略异常、无效结果和审批期间策略变化均拒绝执行。

受限模式下 `ASK` 需要可信插件通过 `scope.register_pre_execute_approval(handler)` 提供同步的一次性审批处理器，且只有处理器明确返回 `True` 才继续；无处理器或无会话时拒绝。CLI 交互模式会在执行前展示工具详情，用户输入 `yes` 才批准一次；非交互终端、详情超限和 `--prompt` 单次模式拒绝。Web 前端的流式对话会展示同样的工具、调用标识、工作区、权限模式、完整参数和审批原因；决定仅绑定当前会话和本次调用，超时（120 秒）、断线、重复提交或详情超限时拒绝。非流式 `/api/chat` 没有通用审批通道，受限模式遇到 `ASK` 拒绝。完全权限模式跳过 `ASK`，仍检查强制授权和 guard；其他模式批准后仍检查策略和 guard，等待期间策略或 guard 变动时拒绝并要求重新发起。

通用审批请求与决定当前保存在内存，刷新或重启后不能恢复；发给前端的完整参数仅供用户核对，可能包含敏感内容。当前没有默认要求 `ASK` 的通用安全策略，现有邮件和文件审批仍各自工作；不要将自动返回 `True` 当作用户授权。

## 工具执行事件

授权和 guard 检查通过后，SA 通过 `tools/execute` waterfall 调用工具；可信插件可使用 `ctx.on("tools/execute", listener)` 包装本次执行。监听器接收只读调用快照和无参数的 `next()`，可以在执行前后记录指标、返回替代结果或直接结束链路；同一监听器的 `next()` 最多调用一次。执行前重新检查工具注册和策略版本，插件卸载时撤销监听器并等待正在运行的监听器完成。

```python
def install(scope, ctx):
    async def around(call, next_):
        # 此处可读取 call.name、call.tool_call_id 等信息。
        result = await next_()
        return result

    ctx.on("tools/execute", around)
```

监听器或工具抛出异常、返回无法序列化的结果时，工具结果为 `UNKNOWN`，不会自动重试。当前同步工具可能阻塞事件循环，此接口尚不提供通用可中断超时、取消或自动重试，也没有 DSH 的按 Agent 过滤作用域。

## 工具执行后策略与输出脱敏

可信插件可通过 `ctx.on("tools/post-execute", hook)` 注册后置监听器。`hook(call, result, next_hook)` 接收只读的调用及结果快照，返回 `PostExecuteDecision`：`PostDecisionKind.ACCEPT` 接受原结果、`REPLACE` 使用提供的字典替换结果、`BLOCK` 阻止返回结果；通过 `await next_hook()` 可继续 Waterfall。多个监听器可调整顺序，插件卸载时注销。处理异常时返回 `UNKNOWN`，不会自动重试已可能执行的操作；没有输出过滤插件时不自动脱敏。

默认 `output-redaction` 插件在后置监听器完成后执行最终脱敏，覆盖工具结果中的常见凭据字段、赋值文本、Bearer 字符串和完整或可见起始的私钥块；脱敏结果带 `output_redacted: true`。可在 `config/profiles/default.yml` 中为 `output-redaction` 设置 `disabled: true` 并重启，或通过插件服务卸载；卸载后结果按其他后置监听器的决定返回，不再自动脱敏，原文可能进入模型上下文、会话日志和 Spill。文件读取结果被修改后不再算作完整读取；审批内容需要脱敏时拒绝展示该审批，避免用户批准与所见不一致的内容。该插件基于有限的模式匹配，可能漏掉编码、拆分或不符合模式的敏感信息，也可能误替换普通内容；它不能代替文件授权或隔离。保护范围是经过 Dispatcher 的工具结果，不覆盖工具调用参数、工具执行期间的中间文件、工具自己提前保存的 Spill、外部服务及历史日志。

`read_file`、`search_files` 和 `glob` 默认可以读取工作区外的本机路径，范围受宿主进程的系统权限限制。在 `config/profiles/default.yml` 中启用 `path-traversal-guard` 并重启可启用工具调用路径检查；该插件不覆盖直接文件操作、其他插件或 MCP 工具。敏感路径拦截插件默认关闭，敏感读取监控与工具结果脱敏插件独立启用。

权限模式存放在用户目录 `~/.secureagent/permissions.json`，Web 顶栏可选择全局模式；也可手动编辑：

```json
{ "mode": "workspace-write" }
```

文件不存在时兼容读取旧的 `SA_SANDBOX_MODE`，两者均未设置时默认 `workspace-write`；Web 保存后配置文件优先。文件格式或模式无效时拒绝继续执行，不回退到更宽权限。配置对后续工具调用生效，不改变已启动的进程；CLI 显式 `--sandbox-mode` 优先并在该 CLI 进程固定。该配置是本机用户权限配置，应由可信用户管理，不能视为对拥有同等系统权限的本机代码的隔离。

模式控制 `create_file`、`write_file`、`edit_file` 的修改范围：`read-only` 拒绝修改，`workspace-write` 允许工作区内修改，`danger-full-access` 允许访问系统权限范围内的工作区外路径。这些工具可通过 `sandbox_permissions` 和 `justification` 申请单次更高权限，需在支持通用审批的 CLI 或 Web 流式会话中获得用户批准；无审批通道或拒绝时不会执行。升级不改变后续调用模式，其他已启用的 guard 仍生效。受限模式编辑仍需独立的内容审批，完全权限模式无需审批；非空文件的 `write_file` 审批尚未实现。删除、恢复和测试工具尚未接入这些文件工具的提权流程。当前检查不能防御本机并发替换路径，直接操作文件系统的代码也不由该工具链限制。

只读模式下，这三个文件写入工具未指定升级时，会提出本次升级到 `workspace-write` 的审批；用户批准后才按工作区写入规则执行。工作区外仍需显式申请 `danger-full-access`。`pwsh` 保持只读沙箱，按现有机制审批执行；需要更宽权限时须单独请求单次升级，命令可能已有副作用，应先检查实际状态。

文件工具提示模型在申请升级时于 `justification` 中说明拟写入内容及其可能后果；Web 审批界面单独展示这段模型说明，并保留完整参数供核对。这是模型生成的说明，不是独立审查或已验证结论，模型仍可能不遵循提示而不发起调用。

## 工具结果通知

可信插件可通过 `ctx.on("tools/result", listener)` 订阅结果通知。监听器接收只读的 `ToolInvocation` 和工具消息快照，只能观察；监听器失败不会改变工具结果或阻止其他监听器。插件卸载时注销，并等待正在执行的监听器。该事件通过 Cordis `ctx.emit()` 发送，目前只支持同步监听器。

Agent 调用在结果脱敏和 Spill 后、会话 `tool/result` 日志记录前发送事件；直接调用 Dispatcher 时，在结果脱敏后发送，不经过 Agent 的 Spill 阶段。两者均提供返回调用方的工具消息。现有会话日志和 `turn_events` 工具监控独立保留。调用上下文中的参数可能包含敏感数据，监听器为可信代码，不应记录秘密；事件不是授权或持久化机制。

## MCP 客户端插件

SA 提供通用的 stdio MCP 客户端插件：可信宿主代码通过 `mcp_client.installer(name, command, args, env=...)` 显式安装，再通过 `ctx.mcpManager.get_client(name)` 获取客户端。`list_tools()` 发现服务端工具，`call_tool(name, arguments)` 发起一次调用；每次调用建立独立子进程和 MCP 会话，不自动重试。卸载插件会注销客户端并等待进行中的调用结束。`ctx.mcpManager.list()` 仅显示非敏感的登记状态，`configured` 不代表连接成功。

这些方法供可信 SA 插件使用；发现的工具不会自动开放给模型。接入具体工具仍须显式注册工具及执行端的参数校验、授权和副作用保护。MCP Server 作为本机子进程运行，持有传入的环境变量，只应配置可信的程序。当前尚不提供通用 HTTP 连接、前端配置、持久连接或自动恢复。

## 邮件 MCP 客户端

邮件功能默认关闭。需要 Node.js 和邮件服务器的 SMTP TLS 账号；受限模式逐封审批发件人、收件人、主题及正文，完全权限模式无需审批。邮件操作记录仍防止同一操作自动重复发送；超时或返回异常时结果标为未知，先检查发件箱，不自动重发。目前只支持纯文本和单个收件人，不支持附件、抄送或 OAuth。

安装社区 [dsh-assembler email-send](https://github.com/TT-Wang/dsh-assembler/tree/main/generated/email-send) MCP Server 的固定版本。安装脚本会增加 TLS 主机名参数，使 SA 可以使用系统 DNS 地址连接，同时继续验证原始 SMTP 域名的证书：

```powershell
./scripts/install_email_mcp.ps1
```

在 `config/profiles/default.yml` 中启用 `send-email`，并在 `email-mcp-client` 的配置中设置 SMTP 主机和端口；在环境中设置 `SA_EMAIL_SMTP_USER`、`SA_EMAIL_SMTP_PASSWORD` 和 `SA_EMAIL_FROM`，然后重启后端。默认使用安装脚本的路径；可通过同一插件的 `server` 配置指定本地 Server 入口，Server 必须支持 `tlsServername` 参数，否则 SA 拒绝派发。SMTP 主机和 TLS 校验由宿主控制，不接受模型指定。MCP Server 以本地子进程运行并接收 SMTP 凭据，只应使用可信的 Server 和依赖。邮件正文和收件人可能进入本地会话日志；不要把密钥放在邮件参数中。

每次邮件操作有持久的 `operation_id`；SA 在工作区 `.secureagent/operations/` 中保存会话、执行参数哈希和操作状态，同一会话中重复的完全相同参数不会自动重发。可通过 `check_email_operation` 查看本地记录和当前 Web 会话中可找到的邮件工具消息。社区 SMTP Server 不提供按操作 ID 查询投递状态：工具消息只能证明 SA 记录过审批请求，不能证明邮件已发送或投递。发送中断、记录写入失败或结果未知时必须核对服务商发件箱；目前没有自动判定可重试或手动解除重复限制的功能。参数哈希按精确内容计算，不识别略微改写或跨会话的语义重复；删除操作数据库会丢失防重复记录。

## 测试

在包含 `tests/` 的开发仓库中运行（公开版本不含测试脚本）：

```powershell
uv run python -m unittest discover -s tests -v
```

## 项目架构

```mermaid
flowchart TD
    User[用户] --> UI[CLI / Web]
    UI --> Agent[LangGraph Agent 循环]
    Agent --> Model[模型 API]
    Agent --> Dispatcher[Dispatcher]
    Dispatcher --> Plugins[工具与安全插件]
    Plugins --> Services[Cordis 服务 / Provider]
    Agent --> Session[本地会话记录]
```

## 工具执行架构

```mermaid
flowchart TD
    Registry[工具注册表] --> Schema[Schema 快照]
    Schema --> Model[模型生成工具调用]
    Model --> Validate[Dispatcher 参数与注册校验]
    Validate --> Pre[前置策略与可选审批]
    Pre -->|允许| Guard[授权与 Guard 检查]
    Guard -->|允许| Execute[tools/execute 与工具执行]
    Execute --> Post[后置策略与输出处理]
    Validate -->|失败| Post
    Pre -->|拒绝或取消| Post
    Guard -->|拒绝| Post
    Post --> Result[工具消息与结果事件]
    Result --> Model
```

模型通过 Schema 提出调用；Dispatcher 执行校验、前置策略、审批及 Guard 检查，工具执行后再处理结果。Agent 可对大型结果进行 Spill，并广播 `tools/result`；直接调用 Dispatcher 时结果事件在后置处理后发送。部分工具还有独立审批。SA 已接入 stdio MCP 客户端；RAG 和跨系统通用幂等恢复尚未完整实现。
