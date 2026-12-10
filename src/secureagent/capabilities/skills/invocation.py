"""User-explicit skill gestures, distinct from model-directed tool calls."""

import re

from secureagent.capabilities.skills.render import render_skill_content

_GESTURE = re.compile(r"(?<!\S)/([a-z0-9]+(?:-[a-z0-9]+)*)(?=\s|$)")


def invoked_names(text):
    """Recognize only standalone tokens in the current direct user message."""
    return list(dict.fromkeys(match.group(1) for match in _GESTURE.finditer(text)))


def user_invocations(text, skills):
    messages = []
    for name in invoked_names(text):
        skill = skills.load_user(name)
        if not isinstance(skill, dict) or skill.get("name") != name:
            continue
        content = render_skill_content(skill)
        if content is None:
            continue
        messages.append({"role": "user", "content": content,
                         "_sa_source": {"kind": "skill-invocation", "version": 1, "name": name}})
    return messages


def is_skill_invocation(message):
    if not isinstance(message, dict) or message.get("role") != "user":
        return False
    source = message.get("_sa_source")
    return (isinstance(source, dict) and source.get("kind") == "skill-invocation"
            and source.get("version") == 1 and isinstance(source.get("name"), str))
