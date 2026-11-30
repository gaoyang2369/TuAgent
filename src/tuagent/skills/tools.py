import json

from pydantic import BaseModel, ConfigDict

from ..tools import ToolContext, ToolOutput, ToolRegistry
from .loader import SkillRegistry

_MAX_INSTRUCTION_CHARS = 16_384


class LoadSkillArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str


def register_skill_tools(registry: ToolRegistry, skills: SkillRegistry) -> None:
    async def load(args: LoadSkillArgs, context: ToolContext) -> ToolOutput:
        try:
            skill = skills.get(args.name)
        except KeyError:
            error = {
                "status": "unknown_skill",
                "name": args.name,
                "available_skills": [meta.name for meta in skills.list()],
            }
            return ToolOutput(json.dumps(error, ensure_ascii=False), is_error=True)
        result = {
            "name": skill.meta.name,
            "description": skill.meta.description,
            "instructions": skill.body[:_MAX_INSTRUCTION_CHARS],
            "truncated": len(skill.body) > _MAX_INSTRUCTION_CHARS,
        }
        return ToolOutput(json.dumps(result, ensure_ascii=False))

    registry.register(
        "load_skill",
        "Read the instructions for one named skill from the catalog.",
        LoadSkillArgs,
        load,
        read_only=True,
    )
