"""Single-device, single-session view for synthetic diagnosis trials only."""

import json
from copy import deepcopy
from dataclasses import replace
from random import Random
from typing import get_args
from uuid import uuid4

from tuagent.diagnosis.record import DEFAULT_DEVICE_ALIASES
from tuagent.messages import AssistantMessage
from tuagent.model import ModelReply, ModelToolResult
from tuagent.telemetry.contracts import TableName

TABLES = get_args(TableName)
HANDLES = {
    "event_ref": "ref",
    "ref": "ref",
    "cursor": "cursor",
    "next_cursor": "cursor",
}


class MaskingError(ValueError):
    """A masked trial must stop before a bad request reaches the next boundary."""


def _map(value, convert, field=None):
    if isinstance(value, dict):
        return {k: _map(v, convert, k) for k, v in value.items()}
    if isinstance(value, list):
        return [_map(v, convert) for v in value]
    if isinstance(value, str):
        return convert(field, value)
    return value


class MaskedProvider:
    """Wrap the provider after SDK projection. Use a fresh instance for every trial.

    Presentation IDs are seeded independently of the source. Evidence handles
    are session-local, even on repeat trials with the same seed and snapshot.
    """

    def __init__(self, provider, table: TableName, *, seed: int):
        if table not in TABLES:
            raise MaskingError("unknown fixture source")
        self.provider = provider
        self.table = table
        self.alias = f"unit_{Random(seed).randrange(10000, 100000)}"
        self.display = f"设备 {self.alias[5:]}"
        self._handles = {}
        self._originals = {}
        self.rejected = False

    def _text(self, text):
        for name, display in DEFAULT_DEVICE_ALIASES.items():
            text = text.replace(
                display, self.display if name == self.table else "其他设备"
            )
        text = text.replace(self.table, self.alias)
        if any(name in text for name in TABLES):
            raise MaskingError("unexpected source in trial context")
        return text

    def _show(self, field, value):
        if field == "source_sha256":
            return "fixture-metadata"
        if field in HANDLES:
            kind = HANDLES[field]
            if kind == "ref" and not value.startswith(self.table + "/"):
                raise MaskingError("unexpected evidence source")
            key = (kind, value)
            if key not in self._handles:
                token = f"{kind}_{uuid4().hex}"
                self._handles[key] = token
                self._originals[token] = key
            return self._handles[key]
        return self._text(value)

    def _restore(self, field, value):
        if field == "table_name":
            if value != self.alias:
                raise MaskingError("unavailable device")
            return self.table
        if field in HANDLES:
            kind, original = self._originals.get(value, (None, None))
            if kind != HANDLES[field]:
                raise MaskingError("unissued evidence handle")
            return original
        return value

    def restore_call(self, call):
        # Malformed JSON cannot reach an SDK handler. Leave it to the SDK
        # validator so the agent can observe and correct the original error.
        try:
            data = json.loads(call.arguments)
        except ValueError:
            if "cursor" in call.arguments or "table_name" in call.arguments:
                raise MaskingError(
                    "unparseable source or pagination arguments"
                ) from None
            return call
        return replace(
            call, arguments=json.dumps(_map(data, self._restore), ensure_ascii=False)
        )

    def _message(self, message):
        content = message.content
        if isinstance(message, ModelToolResult):
            try:
                data = json.loads(content)
            except ValueError:
                # Never forward a partially projected pagination token.
                if "next_cursor" in content:
                    raise MaskingError("unparseable cursor projection") from None
            else:
                content = json.dumps(_map(data, self._show), ensure_ascii=False)
        masked = replace(message, content=self._text(content))
        if isinstance(message, AssistantMessage):
            calls = []
            for call in message.tool_calls:
                try:
                    args = json.loads(call.arguments)
                except ValueError:
                    arguments = self._text(call.arguments)
                else:
                    arguments = json.dumps(_map(args, self._show), ensure_ascii=False)
                calls.append(replace(call, arguments=arguments))
            masked = replace(masked, tool_calls=tuple(calls))
        return masked

    def project(self, request):
        tools = []
        for tool in request.tools:
            params = deepcopy(tool.parameters)
            table = params.get("properties", {}).get("table_name")
            if table is not None:
                table["enum"] = [self.alias]
            tools.append(
                replace(
                    tool,
                    parameters=_map(params, lambda _, value: self._text(value)),
                    description=self._text(tool.description),
                )
            )
        view = replace(
            request,
            system_prompt=self._text(request.system_prompt),
            tools=tuple(tools),
            messages=tuple(map(self._message, request.messages)),
        )
        serialized = repr(view)
        if any(name in serialized for name in TABLES):
            raise MaskingError("unmasked source in model request")
        return view

    async def stream(self, request):
        try:
            async for event in self.provider.stream(self.project(request)):
                if isinstance(event, ModelReply):
                    calls = tuple(
                        self.restore_call(c) for c in event.message.tool_calls
                    )
                    event = replace(
                        event, message=replace(event.message, tool_calls=calls)
                    )
                yield event
        except MaskingError:
            self.rejected = True
            raise
