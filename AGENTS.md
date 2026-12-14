# SA 项目约定

SA 是基于 Python 的单 Agent 应用。LangGraph 编排模型与工具调用，Cordis 管理服务、插件和生命周期。CLI 与 FastAPI 后端共用运行时，Web 前端位于 `frontend/`。

## 从哪里开始

- 修改前先看[当前状态](docs/status/实施进展.md)中与任务有关的部分，再核对[源码](src/secureagent/README_zh.md)、配置和测试。追溯决策或回归时再查[开发记录](docs/status/开发记录.md)。
- Python 3.12+，使用 `uv sync` 同步依赖，`uv add` 添加依赖并维护 `uv.lock`。Windows 使用 ACL runner 时，将 `UV_PROJECT_ENVIRONMENT` 指向工作区外的虚拟环境。
- CLI 使用 `uv run python main.py --workspace <目录>`，也可设置 `SA_WORKSPACE`。Web 后端使用 `uv run python main_web.py`，前端在 `frontend/` 运行 `npm run dev`。安装与运行细节见 [README](README.md)。

## 修改与验证

- 保留用户已有改动，优先复用现有组件，按任务选择工具和实现方式。
- 新插件放在 `src/secureagent/plugins/` 对应目录。每个工具、每种人格分别独立成文件，工具与提示词插件分开。工具定义、业务逻辑和专属提示放在一起，底层能力经服务调用 Provider。显式注册，卸载时撤销注册、监听和提示词。修改装配时核对宿主安装器与 [Profile](config/profiles/default.yml)。
- 不提交凭据。校验外部输入，由执行端落实授权。操作可能已生效但结果未知时，先核实实际状态再决定是否重试。
- 运行与改动相关的检查。权限、审批、幂等和恢复逻辑覆盖拒绝与故障路径。说明验证结果、未运行项及原因。
- 功能或验证状态变化时更新当前状态，详细过程和测试数据写入开发记录。待办与未决问题放入[实现备忘](docs/status/实现备忘.md)。修改项目约定时保持 `AGENTS.md` 和 `CLAUDE.md` 内容一致。
