"""Serializable, in-memory progress receipts for multi-step tasks."""

import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ..tools import ToolContext, ToolOutput, ToolRegistry


class PlanStep(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: str = Field(min_length=1, max_length=32)
    title: str = Field(min_length=1, max_length=64, description="简明中文步骤标题（4~16字）")
    status: Literal["pending", "in_progress", "done", "skipped", "failed"]
    detail: str | None = Field(default=None, max_length=200, description="可选一句话进展或阶段结论")


class PlanArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    goal: str = Field(min_length=1, max_length=160, description="一句话任务目标")
    steps: list[PlanStep] = Field(min_length=1, max_length=8)


def register_plan_tool(registry: ToolRegistry) -> None:
    async def update(args: PlanArgs, context: ToolContext) -> ToolOutput:
        payload = {"status": "ok", **args.model_dump(mode="json")}
        return ToolOutput(json.dumps(payload, ensure_ascii=False), details=payload)

    registry.register(
        "update_plan",
        "制定或更新多步任务的中文目标与步骤进度；每次提交完整规划。",
        PlanArgs,
        update,
        read_only=False,
    )
