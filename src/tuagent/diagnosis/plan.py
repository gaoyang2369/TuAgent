"""Serializable, in-memory progress receipts for multi-step tasks."""

import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..tools import ToolContext, ToolOutput, ToolRegistry


class PlanStep(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: str = Field(min_length=1, max_length=32)
    title: str = Field(min_length=1, max_length=64, description="简明中文步骤标题（4~16字）")
    status: Literal["pending", "in_progress", "done", "skipped", "failed"]
    detail: str | None = Field(default=None, max_length=200, description="可选一句话进展或阶段结论")

    @field_validator("id", mode="before")
    @classmethod
    def integer_id(cls, value):
        return str(value) if type(value) is int else value

    @field_validator("id", "title")
    @classmethod
    def nonblank_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("step id and title must contain non-whitespace text")
        return value.strip()


class PlanArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    goal: str = Field(min_length=1, max_length=160, description="一句话任务目标")
    steps: list[PlanStep] = Field(min_length=1, max_length=8)

    @field_validator("goal")
    @classmethod
    def nonblank_goal(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("goal must contain non-whitespace text")
        return value.strip()

    @field_validator("steps")
    @classmethod
    def unique_ids(cls, steps: list[PlanStep]) -> list[PlanStep]:
        if len({step.id for step in steps}) != len(steps):
            raise ValueError("step ids must be unique")
        return steps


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
