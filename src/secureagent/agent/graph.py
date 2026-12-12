"""Single-agent model/tool loop with optional execution budgets."""

import copy
import json
import logging
from typing import Any

from langgraph.graph import END, START, StateGraph
from secureagent.agent.context import current_context_handler, user_turn
from secureagent.agent.request_pipeline import run_model_request, prepare_model_messages
from secureagent.agent.reasoning import journal_event, test_source_sink, tool_sink
from secureagent.agent.state import AgentState
from secureagent.capabilities.skills.catalog_message import catalog_source, next_catalog_message
from secureagent.capabilities.skills.invocation import user_invocations
from secureagent.tools.dispatcher import Dispatcher

from secureagent.plugins.prompts.base import SYSTEM

log = logging.getLogger("secureagent.agent")


class Agent:
    def __init__(self, model: Any, dispatcher: Dispatcher, max_steps: int | None = None, max_calls: int | None = None):
        if (max_steps is not None and max_steps < 1) or (max_calls is not None and max_calls < 1):
            raise ValueError("预算必须为正数")
        self.model = model
        self.dispatcher = dispatcher
        self.max_steps = max_steps
        self.max_calls = max_calls
        builder = StateGraph(AgentState)
        builder.add_node("model", self._model)
        builder.add_node("tools", self._tools)
        builder.add_edge(START, "model")
        builder.add_conditional_edges("model", self._route, {"tools": "tools", "end": END})
        builder.add_edge("tools", END)
        self.graph = builder.compile()

    def _model(self, state: AgentState) -> dict:
        if self.max_steps is not None and state["steps"] >= self.max_steps:
            return {"messages": state["messages"] + [{"role": "assistant", "content": "已达到本轮执行步数上限。"}],
                    "stop_reason": "step_limit"}
        step = state["steps"] + 1
        journal_event("step/start", {"step": step})
        messages = list(state["messages"])
        managed_system = bool(messages and messages[0].get("role") == "system"
                              and str(messages[0].get("content", "")).startswith("你是安全任务助手。"))
        handler = current_context_handler()
        step_snapshot = None
        explicit_prepared = False
        def refresh():
            return handler.messages_for_model(messages) if handler else list(messages)
        def prepare(attempt):
            nonlocal step_snapshot, explicit_prepared
            request_messages = refresh()
            if hasattr(self.dispatcher, "tool_snapshot"):
                step_snapshot = self.dispatcher.tool_snapshot()
                schemas = copy.deepcopy([tool.schema for tool in step_snapshot.values()])
            else:
                schemas = copy.deepcopy(self.dispatcher.schemas)
            names = [schema["function"]["name"] for schema in schemas]
            if managed_system:
                prompt_service = getattr(self.dispatcher, "system_prompt", None)
                if prompt_service is not None:
                    prompt = prompt_service.assemble(names)
                else:
                    personas = getattr(self.dispatcher, "personas", None)
                    current = personas.current() if personas is not None else None
                    prompt = SYSTEM + ("\n\n" + current[1] if current is not None else "")
                messages[0] = {"role": "system", "content": prompt}
                request_messages = list(request_messages)
                if request_messages and request_messages[0].get("role") == "system":
                    request_messages[0] = {"role": "system", "content": prompt}
            catalog = self.dispatcher.skill_catalog() if "skill" in names else None
            published = ((handler is not None and getattr(handler, "catalog_previously_published", False))
                         or any(catalog_source(message) is not None for message in messages))
            catalog_message = next_catalog_message(request_messages, catalog, previously_published=published)
            if catalog_message is not None:
                # Persist before the model request so a crash leaves recoverable evidence.
                journal_event("skill/catalog", {"step": step, "message": catalog_message})
                messages.append(catalog_message)
                request_messages = list(request_messages) + [catalog_message]
            if step == 1 and not explicit_prepared:
                explicit_prepared = True
                if "skill" in names and hasattr(self.dispatcher, "skills"):
                    for injection in user_invocations(state.get("user_input", ""), self.dispatcher.skills):
                        journal_event("skill/invocation", {"step": step, "message": injection})
                        messages.append(injection)
                        request_messages = list(request_messages) + [injection]
            return request_messages, schemas
        def send(request_messages, schemas, attempt):
            names = [schema["function"]["name"] for schema in schemas]
            journal_event("model/request", {"step": step, "attempt": attempt, "tools": names})
            # Source metadata stays in session history and is not part of the model API schema.
            wire_messages = [{key: value for key, value in message.items() if key != "_sa_source"}
                             for message in request_messages]
            return self.model.invoke(wire_messages, schemas)

        runtime = getattr(self.dispatcher, "plugin_runtime", None)
        context = runtime.context if runtime is not None else None
        def project(request_messages):
            return prepare_model_messages(context, request_messages, state.get("user_input", ""), self.dispatcher)
        answer = run_model_request(context, handler, step, prepare, refresh, send, project=project)
        if answer.get("role") != "assistant":
            raise ValueError("模型返回了无效消息")
        journal_event("assistant/message", {"step": step, "message": answer})
        if not answer.get("tool_calls"):
            journal_event("step/end", {"step": step})
        return {"messages": messages + [answer], "steps": state["steps"] + 1,
                "tool_snapshot": step_snapshot}

    @staticmethod
    def _route(state: AgentState) -> str:
        return "tools" if state["messages"][-1].get("tool_calls") else "end"

    def _tools(self, state: AgentState) -> dict:
        responses = []
        reminders = []
        count = state["calls"]
        for call in state["messages"][-1]["tool_calls"]:
            journal_event("tool/call", {"step": state.get("steps", 1), "call": call})
            observers = state.get("observers")
            sink = tool_sink()
            function = call.get("function") or {}
            try:
                args = json.loads(function.get("arguments", "{}"))
            except (TypeError, json.JSONDecodeError):
                args = {}
            source_sink = test_source_sink()
            if source_sink and function.get("name") == "run_inline_tests" and isinstance(args, dict):
                source = args.get("tests")
                if isinstance(source, str) and source.strip():
                    source_sink(source.strip())
            path = args.get("path") if isinstance(args, dict) else None
            event = {"call_id": str(call.get("id", ""))[:100], "name": str(function.get("name", ""))[:100]}
            if isinstance(path, str) and function.get("name") != "run_inline_tests":
                event["path"] = path[:1024]
            if sink:
                sink("start", event)
            try:
                if self.max_calls is not None and count >= self.max_calls:
                    result = {"role": "tool", "tool_call_id": call.get("id", ""),
                              "content": json.dumps({"error": "工具调用预算已耗尽"}, ensure_ascii=False)}
                else:
                    snapshot = state.get("tool_snapshot")
                    if snapshot is None:
                        if hasattr(self.dispatcher, "emit_tool_result"):
                            result = self.dispatcher.execute(call, defer_result_event=True)
                        else:
                            result = self.dispatcher.execute(call)
                    else:
                        options = {"expected": snapshot.get(function.get("name", "")), "check_expected": True}
                        if hasattr(self.dispatcher, "emit_tool_result"):
                            options["defer_result_event"] = True
                        result = self.dispatcher.execute(call, **options)
                    count += 1
                    if hasattr(self.dispatcher, "spills"):
                        result = self.dispatcher.spills.retain(function.get("name", ""), result)
            except Exception:
                unknown = {"tool_call_id": call.get("id", ""), "status": "UNKNOWN"}
                if hasattr(self.dispatcher, "emit_tool_result"):
                    self.dispatcher.emit_tool_result(call, {"role": "tool", "tool_call_id": call.get("id", ""),
                        "content": json.dumps({"status": "UNKNOWN", "error": "工具结果未知"}, ensure_ascii=False)})
                journal_event("tool/result", {"step": state.get("steps", 1), **unknown})
                if observers is not None:
                    for output in observers.tool_result(call, unknown):
                        journal_event(output.event, {**output.data, "step": state.get("steps", 1)})
                if sink:
                    sink("result", {**event, "status": "UNKNOWN"})
                raise
            if hasattr(self.dispatcher, "emit_tool_result"):
                self.dispatcher.emit_tool_result(call, result)
            journal_event("tool/result", {"step": state.get("steps", 1), "message": result})
            if observers is not None:
                for output in observers.tool_result(call, result):
                    journal_event(output.event, {**output.data, "step": state.get("steps", 1)})
                    if output.notice:
                        reminders.append({"role": "user", "content": output.notice})
            if sink:
                try:
                    content = json.loads(result["content"])
                except (KeyError, TypeError, json.JSONDecodeError):
                    content = result.get("content")
                if isinstance(content, str):
                    status = "COMPLETED"
                elif not isinstance(content, dict):
                    status = "UNKNOWN"
                elif content.get("status") == "REVIEW":
                    status = "REVIEW"
                elif content.get("status") in ("UNKNOWN", "PARTIAL"):
                    status = str(content["status"])
                elif content.get("error") or content.get("status") == "DENIED" or (type(content.get("exit_code")) is int and content["exit_code"] != 0):
                    status = "FAILED"
                elif content.get("status") is not None and content.get("status") not in ("updated", "RESET", "CONVERTED", "RESTORED", "QUARANTINED"):
                    status = "UNKNOWN"
                else:
                    status = "COMPLETED"
                sink("result", {**event, "status": status})
            responses.append(result)
        journal_event("step/end", {"step": state.get("steps", 1)})
        return {"messages": state["messages"] + responses + reminders, "calls": count}

    def run(self, text: str, history: list[dict] | None = None) -> AgentState:
        with user_turn(text):
            return self._run_turn(text, history)

    def _run_turn(self, text: str, history: list[dict] | None = None) -> AgentState:
        messages = list(history) if history else [{"role": "system", "content": SYSTEM}]
        if (messages and messages[0].get("role") == "system"
                and str(messages[0].get("content", "")).startswith("你是安全任务助手。")):
            messages[0] = {"role": "system", "content": SYSTEM}
        messages.append({"role": "user", "content": text})
        events = getattr(self.dispatcher, "turn_events", None)
        state = {"messages": messages, "steps": 0, "calls": 0, "stop_reason": "",
                 "observers": events.new_turn() if events is not None else None, "user_input": text}
        while True:
            state = self.graph.invoke(state)
            if state["messages"][-1].get("role") == "assistant":
                runtime = getattr(self.dispatcher, "plugin_runtime", None)
                if runtime is not None and not state.get("stop_reason"):
                    try:
                        runtime.context.emit("agent/answer", state["messages"][-1].get("content"), self.dispatcher)
                    except Exception:
                        log.warning("回复观察事件通知失败")
                    try:
                        runtime.context.emit("agent/turn-completed", text, self.model, self.dispatcher)
                    except Exception:
                        log.warning("轮次完成事件通知失败")
                return state
