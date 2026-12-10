"""Basic checkpoint-based compaction provider for persisted SA sessions."""

from copy import deepcopy

from secureagent.agent.context import ContextCompactionError
from secureagent.capabilities.skills.catalog_message import catalog_source
from secureagent.capabilities.skills.invocation import is_skill_invocation


def _balanced(messages):
    pending = set()
    for message in messages:
        for call in message.get("tool_calls", []):
            identifier = call.get("id")
            if not isinstance(identifier, str) or not identifier or identifier in pending:
                return False
            pending.add(identifier)
        if message.get("role") == "tool":
            identifier = message.get("tool_call_id")
            if identifier not in pending:
                return False
            pending.remove(identifier)
    return not pending


class BasicCompactionProvider:
    """Summarize a balanced persisted prefix, leaving two user turns intact."""

    def __init__(self, token_meter, *, threshold_ratio=0.8, headroom_tokens=0):
        self.token_meter = token_meter
        self.threshold_ratio = threshold_ratio
        self.headroom_tokens = headroom_tokens

    def compact_if_needed(self, handler, trigger, messages, tools):
        if trigger not in {"pressure", "context-overflow"}:
            raise ValueError("无效的上下文压缩触发类型")
        if handler is None:
            return False
        if trigger == "pressure":
            window = self.token_meter.context_window()
            if window is None or self.headroom_tokens >= window:
                return False
            threshold = min(int(window * self.threshold_ratio), window - self.headroom_tokens)
            if self.token_meter.estimate(messages, tools) < threshold:
                return False
        return self.compact_now(handler)

    def compact_now(self, handler):
        projection = handler.store.load_context_projection(handler.session_id, exclude_turn=handler.turn)
        if projection.messages != handler.history:
            raise ContextCompactionError("会话历史已变化，无法安全压缩；请重新发送请求。")
        if not projection.messages or projection.messages[0].get("role") != "system":
            raise ContextCompactionError("会话缺少系统消息，无法安全压缩。")
        positions = [i for i, (message, source) in enumerate(zip(projection.messages, projection.sources))
                     if message.get("role") == "user" and source.message_index >= 0
                     and catalog_source(message) is None and not is_skill_invocation(message)]
        if len(positions) < 3:
            raise ContextCompactionError("没有足够的较早历史可压缩，请缩短本次输入或新建会话。")
        boundary = positions[-2]
        selected = projection.messages[1:boundary]
        if not selected or not _balanced(selected):
            raise ContextCompactionError("历史包含未配对的工具调用，无法安全压缩。")
        raw = handler.store.load_raw_projection(handler.session_id, exclude_turn=handler.turn)
        try:
            through = raw.sources.index(projection.sources[boundary])
        except ValueError as exc:
            raise ContextCompactionError("会话历史来源无效，无法压缩。") from exc
        summary = handler.summarize(deepcopy(selected))
        if not isinstance(summary, str) or not summary.strip():
            raise ContextCompactionError("摘要为空，原始上下文保持不变。")
        summary = summary.strip()
        if len(summary) >= len(str(selected)):
            raise ContextCompactionError("摘要未缩短历史，原始上下文保持不变。")
        handler.store.append_context_checkpoint(handler.session_id, raw, through, summary, projection.messages, exclude_turn=handler.turn)
        handler.history = handler.store.load_context_projection(handler.session_id, exclude_turn=handler.turn).messages
        return True
