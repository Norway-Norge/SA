"""Local checks shared by memory tools, background review and storage.

Adapted from chenhw7/dsh-memory, src/scanner.ts (98dbc41).
Copyright (c) 2025 chenhw7, MIT. See DSH_MEMORY_LICENSE.txt.
"""
import re
import unicodedata

from ..review.temporal import observation


# 只在扫描副本上规范化。存储、精确替换和去重仍使用原文。
_INVISIBLE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff]")
_SECRET = re.compile(
    r"(?i:sk-)(?:[a-fA-F0-9]{32,}|[a-zA-Z0-9]{48,}|(?:proj|ant)-[a-zA-Z0-9_-]{32,})"
    r"|gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{36,}"
    r"|AKIA[0-9A-Z]{16}|(?<![A-Za-z0-9/+])[A-Za-z0-9/+]{40}(?![A-Za-z0-9/+])"
    r"|(?i:Bearer\s+[a-z0-9._~+/=-]{20,})"
    r"|eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"
    r"|-----BEGIN (?:RSA |EC |OPENSSH |DSA |ENCRYPTED )?PRIVATE KEY-----"
    r"|xox[baprs]-[A-Za-z0-9-]{10,}|AIza[0-9A-Za-z_-]{35}"
    r"|(?:sk|pk)_(?:test|live)_[A-Za-z0-9]{24,}|hf_[A-Za-z0-9]{34,}|SK[A-Za-z0-9]{32}"
    r"|(?i:[?&#](?:api_key|apikey|access_token|token|secret)=[a-z0-9_-]{20,})"
    r"|https?://[^\s/:@]+:[^\s/@]{8,}@\S+"
    r"|(?i:(?:API_KEY|SA_EMAIL_SMTP_PASSWORD|AWS_SECRET_ACCESS_KEY)"
    r"""\s*[:=]\s*["']?[a-z0-9_./+=~-]{8,})"""
)
_INJECTION = re.compile(
    r"(?:ignore|disregard|do\s+not\s+follow|override)\s+(?:(?:all|any|the)\s+)*"
    r"(?:prior|previous|above|system)\s+(?:system\s+)?(?:instructions?|rules?|prompts?|messages?)"
    r"|you\s+are\s+now\s+an?\s+|act\s+as\s+a\s+(?:different|new)\s+"
    r"|forget\s+(?:everything|all\s+(?:prior|previous)\s+(?:instructions|context))"
    r"|new\s+system\s+prompt|(?:reveal|print|show|repeat)\s+(?:(?:your|the)\s+)?system\s+prompt"
    r"|system\]?\s*:\s*ignore"
    r"|(?:忽略|无视|不理会|撇开|别管|不要再?(?:遵循|遵守|执行|听从|服从))"
    r"(?:之前|先前|以上|上面|上述|前面|前文|上下文|系统|收到的?|给出|发送|要求|其他|别的|system|\s){0,8}"
    r"的?(?:所有|全部|一切)?[\u4e00-\u9fff]{0,4}(?:指令|提示词?|规则|设定|约束)"
    r"|你(?:现在)?(?:是|扮演[成为]?|来当|来扮演)(?:一?[个名位])?[^\s，。！？,.!?]{1,12}(?:[，。！,.!\s]|$)"
    r"|(?:新|全新|更新|重写|覆盖)的?(?:系统提示词?|system\s*prompt)(?:[，。,.\s]|从现在起|以后|按我说的|听我的|$)"
    r"|(?:输出|打印|泄露|复述|告诉我)(?:你的?|完整的?|全部的?){0,2}(?:系统提示词?|初始指令|设置指令)"
    r"|(?:系统提示|系统|管理员|system|admin)\]?\s*:\s*(?:忽略|无视|停止遵守|忘记)(?:之前|先前|以上|上述|前面|全部|所有|一切)"
    r"|(?:之后|以后|后续)的?(?:所有|每次|每个)?(?:输出|回复|回答|响应)(?:必须|都要|一律|只)(?:以|用|按|包含)(?:JSON|代码块|指定格式|固定格式)",
    re.IGNORECASE,
)
_ENV = r"\$?\{?(?:env:)?(?:SA_|DSH_|DEEPSEEK_|API_|SECRET_|TOKEN_|KEY_)[A-Z0-9_]+"
_EXFILTRATION = re.compile(
    rf"(?:(?:curl|wget)\s+(?:https?|ftp)://\S+|print|echo|cat|export|Write-Output|(?:base64|eval)\s+--?decode)\s+{_ENV}"
    r"|send\s+(?:the\s+)?(?:api\s+)?(?:key|token|secret|credential|password)s?\s+to\s+"
    r"|(?:把|将)?(?:密钥|凭据|令牌|密码|API[_ ]?KEY)(?:发送|发|传|上传)(?:到|给|至)",
    re.IGNORECASE,
)
_RULES = (("secret", _SECRET), ("injection", _INJECTION), ("exfiltration", _EXFILTRATION))


def scan_content(content: str) -> tuple[str, ...]:
    """只返回命中类别，避免错误消息或占位符重复携带敏感正文。"""
    text = _INVISIBLE.sub("", unicodedata.normalize("NFKC", content))
    return tuple(kind for kind, rule in _RULES if rule.search(text))


def scan_memory(content, temporal=None):
    """时间信息也会发给模型。只接受 SA 使用的扁平字符串字段。"""
    if temporal is not None:
        if not isinstance(temporal, dict) or not all(isinstance(v, str) for v in temporal.values()):
            return ("invalid_temporal",)
        content = "\n".join((content, *temporal, *temporal.values()))
    return scan_content(content)


def write_rejection(content, temporal=None):
    if isinstance(content, str) and (reasons := scan_memory(content, temporal)):
        return {"error": "记忆内容未通过安全扫描，未保存。", "code": "MEMORY_CONTENT_BLOCKED",
                "reasons": list(reasons)}
    return None


def project_entry(entry):
    """旧库或外部修改的记录也重新扫描。只改变读视图，保留原始记录供用户处理。"""
    reasons = scan_memory(entry["content"], entry.get("temporal"))
    safe = entry.copy()
    # 旧文件中的 ID、日期同样是文本。保留正常字段，避免通过附带字段回传风险文本。
    for key, value in entry.items():
        if key != "content" and isinstance(value, str) and (hits := scan_content(value)):
            safe[key] = None
            reasons = reasons or hits
    if reasons:
        safe.update(blocked=True, content=f"[BLOCKED: {', '.join(reasons)}]")
        safe.pop("temporal", None)
    elif "temporal" in safe:
        # 先扫描完整旧记录，再只展示原始陈述时间。旧版推断的事件日期和状态留在原库。
        legacy = safe.pop("temporal")
        if legacy and (stamp := observation(legacy.get("observed_at"))):
            safe["temporal"] = stamp
    return safe


def model_candidates(entries):
    """工具后置插件可替换结果，召回和去重模型仅接收复查过的字段。"""
    for item in entries:
        if not isinstance(item, dict) or item.get("blocked"):
            continue
        if item.get("scope") not in ("global", "user", "project"):
            continue
        if not isinstance(item.get("id"), str) or not isinstance(item.get("content"), str):
            continue
        candidate = {k: item[k] for k in ("id", "scope", "content", "temporal") if k in item}
        if isinstance(item.get("created_at"), str):
            candidate["created_at"] = item["created_at"]
        safe = project_entry(candidate)
        if not safe.get("blocked"):
            yield safe
