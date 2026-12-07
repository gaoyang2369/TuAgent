"""Remove credentials from optional observations without modifying model inputs."""

import json
import re
from dataclasses import replace

from .messages import AssistantMessage

MASK = "[REDACTED]"
_KEY = (
    r"(?:[\w.-]{0,64}[_-])?(?:password(?:[_-]?hash)?|passwd|pwd|pw|secret(?:[_-]?key)?|(?:api|private)[_-]?key|"
    r"(?:access[_-]?|refresh[_-]?|metrics[_-]?)?token|authorization|"
    r"database[_-]?url|cookie|jwt|密码|口令|密钥)"
)
_FIELD = re.compile(rf"""(?i)(?<!\w)["']?{_KEY}["']?\s*[:=：]\s*""")
_SCALAR = re.compile(r"""(?:\[REDACTED\]|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|[^\s,;&}\]]+)""")
_DECODER = json.JSONDecoder()
_CREDENTIAL = re.compile(
    r"(?i)\b(?:bearer|basic)\s+[A-Za-z0-9+/=._~-]+|"
    r"\bsk-[A-Za-z0-9_-]+|\beyJ[A-Za-z0-9_-]*\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+|"
    r"\b[a-z][a-z0-9+.-]{0,31}://[^\s/@]+:[^\s/@]+@[^\s'\"<>]+"
)
_HEADER = re.compile(
    r"(?im)^([ \t]*(?:authorization|proxy-authorization|cookie|set-cookie)\s*:)[^\r\n]+"
)


def redact_value(value, secrets=()):
    if isinstance(value, dict):
        return {
            redact_text(key, secrets): MASK
            if re.fullmatch(_KEY, key, re.I)
            else redact_value(item, secrets)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [redact_value(item, secrets) for item in value]
    return redact_text(value, secrets) if isinstance(value, str) else value


def _unique_fields(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Ambiguous JSON object")
    return result


def redact_text(text: str, secrets=()) -> str:
    if text.lstrip().startswith(("{", "[")):
        try:
            obj = json.loads(text, object_pairs_hook=_unique_fields)
        except json.JSONDecodeError:
            pass
        except (ValueError, RecursionError):
            return MASK
        else:
            clean = redact_value(obj, secrets)
            if clean != obj:
                return json.dumps(clean, ensure_ascii=False)
            return text
    for secret in secrets:
        if secret:
            text = text.replace(secret, MASK)
    text = _HEADER.sub(lambda m: m[1] + " " + MASK, text)
    text = _CREDENTIAL.sub(MASK, text)
    parts = []
    pos = 0
    while match := _FIELD.search(text, pos):
        start = match.end()
        parts.extend((text[pos:start], MASK))
        if text[start:start + 1] in ("{", "[") and not text.startswith(MASK, start):
            # A credential embedded in prose or an error can itself be an object.
            try:
                _, pos = _DECODER.raw_decode(text, start)
            except (ValueError, RecursionError):
                return "".join(parts)
        else:
            scalar = _SCALAR.match(text, start)
            pos = scalar.end() if scalar else start
    return "".join((*parts, text[pos:])) if parts else text


def redact_message(message):
    fields = {"content": redact_text(message.content)}
    if isinstance(message, AssistantMessage):
        fields["tool_calls"] = tuple(
            replace(
                call,
                id=redact_text(call.id),
                name=redact_text(call.name),
                arguments=redact_text(call.arguments),
            )
            for call in message.tool_calls
        )
    elif hasattr(message, "tool_call_id"):
        fields["tool_call_id"] = redact_text(message.tool_call_id)
    return replace(message, **fields)
