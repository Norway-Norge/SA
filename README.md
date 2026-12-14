# SecureAgent Harness

**SA** 是一个用 Python 编写的单 Agent 应用。你可以在终端或浏览器里让它查阅代码、修改文件、搜索网页，或在需要时申请一次操作授权。

LangGraph 编排对话和工具调用，Cordis 管理插件与共享服务。你可以用一份 YAML 配置选择工具、权限策略和记忆插件。CLI 和 Web 共用同一套配置。


## 运行

从仓库根目录运行以下 PowerShell 命令。需要 Python 3.12+、[uv](https://docs.astral.sh/uv/) 和支持 Chat Completions、工具调用的模型服务。使用 Web 界面还需要 Node.js 和 npm。

首次体验推荐使用[入门配置](config/profiles/quickstart.yml)。它只提供文件查阅、搜索和长结果续读，启用路径检查和输出脱敏，无需配置邮箱或安装 PowerShell 沙箱。

### 准备环境

```powershell
$env:UV_PROJECT_ENVIRONMENT = "$HOME\.secureagent\venv"
$env:SA_PROFILE = (Resolve-Path -LiteralPath .\config\profiles\quickstart.yml).Path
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

## 文档

详见 [docs](docs/)；快速启动配置见 [quickstart.yml](docs/examples/quickstart.yml)。

## 测试

开发仓库中运行（公开版本不包含 tests/）：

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
