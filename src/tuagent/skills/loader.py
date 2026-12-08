"""Discover local SKILL.md files and expose a metadata-only catalog."""

import json
import re
from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path
from textwrap import dedent


class SkillLoadError(ValueError):
    """A skill could not be read or its metadata is invalid."""


@dataclass(frozen=True, slots=True)
class SkillMeta:
    name: str
    description: str
    path: Path


@dataclass(frozen=True, slots=True)
class Skill:
    meta: SkillMeta
    body: str


def _validate(skill: Skill) -> None:
    meta = skill.meta
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", meta.name):
        raise SkillLoadError(f"{meta.path}: invalid skill name {meta.name!r}")
    if meta.name != meta.path.parent.name:
        raise SkillLoadError(f"{meta.path}: name must match its directory")
    if not meta.description.strip() or not skill.body.strip():
        raise SkillLoadError(f"{meta.path}: description and body must be nonempty")


def _scalar(lines: list[str]) -> str:
    """Read a string field, including quoted, folded and literal descriptions."""
    first = lines[0].strip()
    rest = dedent("\n".join(lines[1:])).strip()
    if first in {">", ">-", ">+", "|", "|-", "|+"}:
        return rest if first.startswith("|") else " ".join(rest.split())
    value = " ".join(filter(None, (first, rest.replace("\n", " ")))).strip()
    if value.startswith('"'):
        parsed, end = json.JSONDecoder().raw_decode(value)
        if value[end:].strip() and not value[end:].lstrip().startswith("#"):
            raise ValueError("Invalid quoted value")
        return str(parsed)
    if value.startswith("'"):
        quoted = re.fullmatch(r"'((?:[^']|'')*)'(?:\s+#.*)?", value)
        if not quoted:
            raise ValueError("Invalid quoted value")
        return quoted[1].replace("''", "'")
    return re.split(r"(?:^|\s+)#", value, maxsplit=1)[0].strip()


def load_skill(path: Path) -> Skill:
    """Read a UTF-8 skill with name and description in its opening frontmatter."""
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
        if not lines or lines[0].rstrip() != "---":
            raise ValueError("Expected opening --- frontmatter delimiter")
        try:
            end = next(i for i in range(1, len(lines)) if lines[i].rstrip() == "---")
        except StopIteration:
            raise ValueError("Missing closing --- frontmatter delimiter") from None
        fields: dict[str, list[str]] = {}
        current: list[str] | None = None
        for line in lines[1:end]:
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            if line[0].isspace() and current is not None:
                current.append(line)
                continue
            field = re.fullmatch(r"([\w-]+):(?:\s+(.*)|$)", line)
            if not field or field[1] in fields:
                raise ValueError(f"Invalid or duplicate frontmatter field: {line!r}")
            current = [field[2] or ""]
            fields[field[1]] = current
        name, description = (_scalar(fields[key]) for key in ("name", "description"))
        skill = Skill(
            SkillMeta(name, description, path), "\n".join(lines[end + 1 :]).strip()
        )
    except (OSError, ValueError, KeyError) as exc:
        raise SkillLoadError(f"{path}: {exc}") from exc
    _validate(skill)
    return skill


class SkillRegistry:
    def __init__(self) -> None:
        self._skills: dict[str, Skill] = {}

    def register(self, skill: Skill) -> None:
        _validate(skill)
        if skill.meta.name in self._skills:
            raise SkillLoadError(f"Duplicate skill name {skill.meta.name!r}")
        self._skills[skill.meta.name] = skill

    def load_dir(self, root: Path, *, allowed_names: Collection[str] | None = None) -> None:
        """Add all immediate child skills together, in directory-name order."""
        if not root.is_dir():
            raise SkillLoadError(f"{root}: expected a skill directory")
        staged = SkillRegistry()
        staged._skills.update(self._skills)
        for path in sorted(root.glob("*/SKILL.md"), key=lambda path: path.parent.name):
            if allowed_names is None or path.parent.name in allowed_names:
                staged.register(load_skill(path))
        self._skills = staged._skills

    def list(self) -> tuple[SkillMeta, ...]:
        return tuple(self._skills[name].meta for name in sorted(self._skills))

    def get(self, name: str) -> Skill:
        return self._skills[name]

    def catalog_prompt(self) -> str:
        entries = (
            f"- {meta.name}: {' '.join(meta.description.split())}"
            for meta in self.list()
        )
        return "\n".join(
            ("可用 Skills。匹配任务时先调用 load_skill 加载规程。", *entries)
        )
