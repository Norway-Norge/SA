# SecureAgent Harness

**SA** 是一个用 Python 编写的单 Agent 应用。你可以在终端或浏览器里让它查阅代码、修改文件、搜索网页，或在需要时申请一次操作授权。

LangGraph 编排对话和工具调用，Cordis 管理插件与共享服务。你可以用一份 YAML 配置选择工具、权限策略和记忆插件。CLI 和 Web 共用同一套配置。

[运行](#运行) · [工具与权限](docs/工具执行.md) · [插件配置](docs/backend-plugin-profiles.md) · [项目状态](docs/status/实施进展.md)

## 运行

从仓库根目录运行以下 PowerShell 命令。需要 Python 3.12+、[uv](https://docs.astral.sh/uv/) 和支持 Chat Completions、工具调用的模型服务。使用 Web 界面还需要 Node.js 和 npm。

首次体验推荐使用[入门配置](docs/examples/quickstart.yml)。它只提供文件查阅、搜索和长结果续读，启用路径检查和输出脱敏，无需配置邮箱或安装 PowerShell 沙箱。

### 准备环境

```powershell
$env:UV_PROJECT_ENVIRONMENT = "$HOME\.secureagent\venv"
$env:SA_PROFILE = (Resolve-Path -LiteralPath .\docs\examples\quickstart.yml).Path
uv sync
if (-not (Test-Path -LiteralPath .env)) { Copy-Item -LiteralPath .env.example -Destination .env }
```

在 `.env` 中填写模型服务提供的值。将 `SA_WORKSPACE` 设为 `.` 即可用当前仓库试读。

```dotenv
SA_API_KEY=你的模型密钥
SA_MODEL=模型名称
SA_BASE_URL=兼容接口的基础地址
SA_WORKSPACE=.
```

> 工具读取的内容可能发送给模型服务。请使用适合分享的测试目录，勿提交 `.env`。上面的环境变量只在当前终端生效，换终端启动 SA 时需重新设置。

### 在终端中使用

```powershell
uv run python main.py
```

试着输入「读取 README.md，告诉我怎么启动 Web 界面，并指出对应的小节」。也可用 `--workspace` 指定其他目录，或用 `--prompt` 执行一次任务。

### 在浏览器中使用

在完成环境准备的终端启动后端。

```powershell
uv run python main_web.py
```

在另一个终端从仓库根目录启动前端。

```powershell
Set-Location frontend
npm ci
npm run dev
```

打开 [Web 界面](http://127.0.0.1:5500/)，实际端口以 Vite 输出为准。前端将 `/api` 转发到 `127.0.0.1:8000`。本地 API 默认没有用户认证，请勿对外开放。

## 选择插件与权限

`SA_PROFILE` 指向一份完整配置的绝对路径。未设置时，SA 加载[仓库默认配置](config/profiles/default.yml)。修改配置后重启 CLI 或 Web 后端。

**切换前请注意**，默认配置启用了邮件发送，缺少本地 MCP Server 或 SMTP 凭据会导致初始化失败。它还关闭了敏感路径拦截、工作区路径拦截和输出脱敏。部分文件工具可以读取工作区外的文件，完全权限模式会跳过审批。

| 想做什么 | 从这里开始 |
| --- | --- |
| 控制工具启停，替换 Provider | [插件配置与装配](docs/backend-plugin-profiles.md) |
| 编辑文件、运行 PowerShell、处理审批和失败 | [工具执行与权限](docs/工具执行.md) · [敏感路径检查](docs/敏感路径插件.md) |
| 接入外部工具或发送邮件 | [MCP 与邮件](docs/MCP与邮件.md) |
| 跨会话召回信息，配置存储与过期策略 | [长期记忆](docs/长期记忆.md) |

## 开发

从[后端源码导航](src/secureagent/)了解一次请求的处理过程。以文件读取为例，[工具插件](src/secureagent/plugins/tools/filesystem/)定义模型能调用的操作，`ctx.fs` 将请求交给[本地文件 Provider](src/secureagent/plugins/providers/filesystem/)。

在包含 `tests/` 的开发仓库中，运行 `uv run python -m unittest discover -s tests -v` 执行后端测试。若当前终端已设置入门配置，建议在独立终端使用测试所需的配置。

[项目约定](AGENTS.md) · [当前状态](docs/status/实施进展.md) · [开发记录](docs/status/开发记录.md) · [待办与未决问题](docs/status/实现备忘.md)
