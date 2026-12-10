"""Registry for trusted, locally registered tool capabilities."""

from collections.abc import Callable
from dataclasses import dataclass
from threading import RLock


@dataclass(frozen=True)
class ToolDefinition:
    name: str
    schema: dict
    handler: Callable[[dict], dict]
    permission_request: Callable | None = None
    execution_context: Callable | None = None
    on_result_changed: Callable | None = None
    render_result: Callable | None = None


class ToolRegistry:
    def __init__(self):
        self._tools: dict[str, ToolDefinition] = {}
        self._lock = RLock()

    def register(self, schema: dict, handler: Callable[[dict], dict], *, permission_request=None, execution_context=None, on_result_changed=None, render_result=None) -> Callable[[], None]:
        """Register a tool and return an idempotent, registration-specific disposer."""
        function = schema.get("function")
        name = function.get("name") if isinstance(function, dict) else None
        parameters = function.get("parameters") if isinstance(function, dict) else None
        if not isinstance(name, str) or not name or not isinstance(parameters, dict):
            raise ValueError("工具定义无效")
        if not callable(handler):
            raise TypeError("工具处理函数必须可调用")
        if permission_request is not None and not callable(permission_request):
            raise TypeError("权限请求解析器必须可调用")
        if execution_context is not None and not callable(execution_context):
            raise TypeError("执行上下文必须可调用")
        if on_result_changed is not None and not callable(on_result_changed):
            raise TypeError("结果变更处理器必须可调用")
        if render_result is not None and not callable(render_result):
            raise TypeError("结果渲染器必须可调用")
        definition = ToolDefinition(name, schema, handler, permission_request, execution_context, on_result_changed, render_result)
        with self._lock:
            if name in self._tools:
                raise ValueError(f"工具已注册：{name}")
            self._tools[name] = definition

        def dispose() -> None:
            with self._lock:
                if self._tools.get(name) is definition:
                    del self._tools[name]

        return dispose

    def get(self, name: str) -> ToolDefinition | None:
        with self._lock:
            return self._tools.get(name)

    def snapshot(self) -> dict[str, ToolDefinition]:
        with self._lock:
            return dict(self._tools)

    @property
    def schemas(self) -> list[dict]:
        with self._lock:
            return [tool.schema for tool in self._tools.values()]
