"""Read verified business archives within the authenticated run owner's scope."""

import json
from dataclasses import dataclass
from datetime import UTC
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from tuagent.telemetry.contracts import TableName
from tuagent.tools import ToolContext, ToolOutput, ToolRegistry

from app.models.tables import DiagnosisRecord
from app.services.device_registry import device_aliases
from app.services.tool_guard import forbidden_device

NOTICE = "仅作历史参考，当前结论须以本次遥测取证为准"


class HistoryArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    table_name: TableName | None = None
    primary_code: str | None = Field(default=None, max_length=16)
    limit: int = Field(default=5, ge=1, le=10)


@dataclass(frozen=True)
class HistorySearch:
    user_id: str
    sessions: async_sessionmaker[AsyncSession]
    allowed_sources: frozenset[TableName]

    def register(self, registry: ToolRegistry) -> None:
        registry.register(
            "search_diagnosis_history",
            "检索本人已核验的历史诊断摘要。" + NOTICE,
            HistoryArgs,
            self.search,
            read_only=True,
        )

    async def search(self, args: HistoryArgs, context: ToolContext) -> ToolOutput:
        # accepted_record is the archive writer, including for pre-checkpoint rows.
        if args.table_name is not None and args.table_name not in self.allowed_sources:
            return forbidden_device(self.allowed_sources)
        record = DiagnosisRecord
        query = select(
            record.id,
            record.created_at,
            record.table_name,
            record.primary_code,
            record.subject_type,
            record.summary,
            record.requested_range_beijing,
        ).where(
            record.user_id == self.user_id, record.table_name.in_(self.allowed_sources)
        )
        if args.table_name is not None:
            query = query.where(record.table_name == args.table_name)
        if args.primary_code is not None:
            query = query.where(
                record.primary_code == args.primary_code.strip().upper()
            )
        async with self.sessions() as db:
            rows = (
                await db.execute(
                    query.order_by(record.created_at.desc(), record.id).limit(
                        args.limit
                    )
                )
            ).all()
        aliases = device_aliases()
        beijing = ZoneInfo("Asia/Shanghai")
        items = [
            {
                "record_id": row.id,
                "created_at_beijing": row.created_at.replace(tzinfo=UTC)
                .astimezone(beijing)
                .isoformat(),
                "device_name": aliases.get(row.table_name, "未知设备"),
                "primary_code": row.primary_code,
                "subject_type": row.subject_type,
                "summary": row.summary,
                "requested_range_beijing": row.requested_range_beijing,
            }
            for row in rows
        ]
        payload = {"notice": NOTICE, "records": items}
        return ToolOutput(json.dumps(payload, ensure_ascii=False), details=payload)
