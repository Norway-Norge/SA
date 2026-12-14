# 后端插件 Profile

SA 的后端 Loader 读取可信 YAML 文件，控制已登记的内置插件。未指定 `SA_PROFILE` 时，自动读取仓库内 `config/profiles/default.yml`；也可以通过 `SA_PROFILE` 指定其他绝对路径。修改配置后需要重启后端；不提供前端管理、自动发现新插件或热重载。

PowerShell 示例：

```powershell
$env:SA_PROFILE = 'G:\SA\config\profiles\default.yml'
```

该变量对当前 PowerShell 会话及由其启动的后端生效。使用其他目录时，请改成实际的绝对路径。文件内容示例：

```yaml
version: 1
mode: overlay
plugins:
  - id: web-search
    name: web-search
  - id: web-fetch
    name: web-fetch
    disabled: true
  - id: sensitive-path-guard
    name: sensitive-path-guard
    disabled: true
  - id: path-traversal-guard
    name: path-traversal-guard
    disabled: true
  - id: output-redaction
    name: output-redaction
```

`plugins` 是插件条目列表。`mode: compose` 表示内置插件必须列在清单中才参与装配；默认文件采用此模式。`mode: overlay`（省略时的默认值）只覆盖列出的插件，保留其余原有配置。`disabled: true` 表示关闭；省略时表示明确启用。`when: auto` 对仍有平台或启动条件的插件保留原来的判断；即使列在清单中，也不代表该插件已实际加载。当前 `id` 和 `name` 必须相同；也兼容旧版 ID 到布尔值的映射。

已支持以下插件参数，其他条目暂不接受非空 `config`：

```yaml
- id: base-system
  name: base-system
  config:
    persona: catgirl
- id: compaction-provider-basic
  name: compaction-provider-basic
  config:
    threshold_ratio: 0.8
    headroom_tokens: 0
- id: email-mcp-client
  name: email-mcp-client
  config:
    host: smtp.qq.com
    port: 465
    server: "" # 空字符串使用内置默认路径
- id: tests-provider-docker
  name: tests-provider-docker
  config:
    image: secureagent-p0-tests:local
```

`fs-provider-local` 是否装配由它的插件条目决定；当前仅实现本地 Provider。邮件用户名、SMTP 密码和发件人身份仍从环境读取，不写入 Profile。

`compaction-provider-basic` 为 `ctx.compaction` 提供压缩实现；`context-pressure` 在每次模型请求前通过该服务检查压力，`context-recovery` 则在模型明确返回上下文溢出错误时请求压缩并重试一次。两种触发插件可分别关闭。服务同一时间只接受一个 Provider；没有 Provider 时自动检查不会压缩，也不会自动重试，手动 `/compact` 明确报错。插件卸载后可通过可信插件注册其他兼容 Provider。

在已设置正整数 `SA_CONTEXT_WINDOW` 时，基础 Provider 根据模型消息和工具 Schema 的估算值决定是否主动压缩历史。触发阈值为窗口乘以 `threshold_ratio`，与窗口减去 `headroom_tokens` 中较小者；`threshold_ratio` 必须大于 0 且小于 1，`headroom_tokens` 必须为非负整数。窗口未配置或预留空间不小于窗口时跳过主动压缩。估算并非精确分词，且当前仅 Web 会话有持久化压缩；它不能压缩当前轮次中的工具结果。为兼容旧 Profile，若 Provider 没有自己的 `config`，仍读取 `context-pressure` 的旧配置；两处均配置时以 Provider 的配置为准。

搜索、抓取、邮件、两个路径插件和输出脱敏的启用状态由 Profile 控制，旧的 `SA_WEB_SEARCH_ENABLED`、`SA_WEB_FETCH_ENABLED`、`SA_EMAIL_ENABLED`、`SA_SENSITIVE_PATH_GUARD`、`SA_PATH_TRAVERSAL_GUARD`、`SA_OUTPUT_REDACTION_ENABLED` 不再控制这些插件。启用搜索仍需要原有搜索服务配置和凭据，启用邮件仍需要原有 MCP 和 SMTP 配置，启用 PowerShell 仍需系统能够找到可执行文件。默认 Profile 保留迁移时本机的插件状态，其他安装环境请根据需要调整。Profile 仅控制装配，不代替执行时的权限策略。

Loader 只接受内置目录登记的插件 ID。未知 ID、重复键、无效格式、关闭强制授权插件、缺失依赖或显式启用但启动条件不满足时会报错；装配失败会逆序撤销本次已安装插件。部分插件成组依赖，例如 `web-search` 需要 `web-search-provider-deepseek`，文件工具需要 `fs-provider-local`；只关闭 Provider 而保留依赖工具会导致启动失败。

完整内置清单见 `config/profiles/default.yml`。插件安装器和装配次序仍在 `runtime/assembly.py` 中，Loader 按配置筛选并管理安装；目前修改 YAML 中的顺序不会重排实际加载顺序。当前不支持 DSH 的 bundle 分层、patch、不同的插件实例 ID 和未列出的插件参数；API 密钥和邮箱身份信息继续使用环境配置。进程内插件仍使用宿主权限。
