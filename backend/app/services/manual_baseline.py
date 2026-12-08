"""Read the SDK's v1 baseline index and locate its PDF originals by content."""

import hashlib
import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from pydantic import ValidationError
from pypdf import PdfReader

from app.core.config import Settings
from app.schemas.manuals import DetectedManualMetadata, ManualInspectResponse

from .manual_storage import INDEX_NAME

SHA256 = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True)
class BaselineEntry:
    sha256: str
    metadata: DetectedManualMetadata


@dataclass(frozen=True)
class BaselineFile:
    path: Path
    file_name: str
    size: int


@lru_cache(maxsize=16)
def _read_index(path: Path, mtime_ns: int, size: int) -> tuple[BaselineEntry, ...]:
    entries = []
    with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as db:
        if db.execute("PRAGMA user_version").fetchone()[0] != 1:
            return ()
        for manifest, digest in db.execute("SELECT manifest, sha256 FROM manuals"):
            if not isinstance(digest, str) or not SHA256.fullmatch(digest):
                continue
            try:
                metadata = DetectedManualMetadata.model_validate_json(manifest)
            except ValidationError:
                continue
            if metadata.document_number and metadata.edition:
                entries.append(BaselineEntry(digest, metadata))
    return tuple(entries)


def baseline_entries(settings: Settings) -> tuple[BaselineEntry, ...]:
    try:
        path = (settings.default_manual_index_dir / INDEX_NAME).resolve()
        stat = path.stat()
        return _read_index(path, stat.st_mtime_ns, stat.st_size)
    except (OSError, RuntimeError, sqlite3.Error):
        return ()


@lru_cache(maxsize=256)
def _pdf_digest(path: Path, mtime_ns: int, size: int) -> str:
    with path.open("rb") as pdf:
        return hashlib.file_digest(pdf, "sha256").hexdigest()


def baseline_files(settings: Settings) -> dict[str, BaselineFile]:
    indexed = {entry.sha256 for entry in baseline_entries(settings)}
    if not indexed:
        return {}
    directory = (
        settings.default_manual_pdf_dir or settings.default_manual_index_dir.parent
    )
    try:
        root = directory.resolve(strict=True)
        candidates = sorted(root.iterdir())
    except (OSError, RuntimeError):
        return {}
    files = {}
    for candidate in candidates:
        if candidate.suffix.lower() != ".pdf":
            continue
        try:
            path = candidate.resolve(strict=True)
            if not path.is_relative_to(root) or not path.is_file():
                continue
            stat = path.stat()
            digest = _pdf_digest(path, stat.st_mtime_ns, stat.st_size)
        except (OSError, RuntimeError):
            continue
        if digest in indexed:
            files.setdefault(digest, BaselineFile(path, candidate.name, stat.st_size))
    return files


def _first(pattern: str, text: str) -> str:
    match = re.search(pattern, text, re.IGNORECASE)
    return match.group() if match else ""


def _detect(text: str) -> DetectedManualMetadata:
    # Bare dotted numbers are common section numbers. Require a firmware cue.
    versions = re.findall(
        r"(?:\bfirmware(?:\s+version)?[\s:]*|\b(?=V\d)|\b(?=\d+\.\d+\s*(?:SP|HF)))"
        r"(V?\d+\.\d+(?:\s*SP\d+)?(?:\s*HF\d+)?)\b(?!\.\d)",
        text,
        re.IGNORECASE,
    )
    language = "en"
    if re.search(r"\bzh[-_]CN\b|[\u4e00-\u9fff]", text, re.IGNORECASE):
        language = "zh-CN"
    elif re.search(
        r"\ben[-_]US\b|\bUS English\b|\bAmerican English\b", text, re.IGNORECASE
    ):
        language = "en-US"
    return DetectedManualMetadata(
        document_number=_first(r"\bA5E[0-9A-Z]{6,}(?:-[0-9A-Z]+)?\b", text),
        edition=_first(r"\b(?:0[1-9]|1[0-2])/(?:19|20)\d{2}\b", text),
        language=language,
        device_series=_first(r"\bSINAMICS\s+[A-Z]\d{3}[A-Z0-9-]*\b", text),
        control_units=list(
            dict.fromkeys(re.findall(r"\bCU\d{3}[A-Z0-9_-]*\b", text, re.IGNORECASE))
        ),
        firmware_versions=list(dict.fromkeys(versions)),
    )


def inspect_pdf_metadata(
    pdf_path: Path, sha256: str, settings: Settings
) -> ManualInspectResponse:
    baseline = next((e for e in baseline_entries(settings) if e.sha256 == sha256), None)
    detected = baseline.metadata if baseline else DetectedManualMetadata()
    page_count = None
    try:
        with pdf_path.open("rb") as pdf:
            reader = PdfReader(pdf)
            page_count = len(reader.pages)
            if baseline is None:
                info = reader.metadata or {}
                parts = [str(info.get(key) or "") for key in ("/Title", "/Subject")]
                parts.extend(
                    reader.pages[i].extract_text() or ""
                    for i in range(min(5, page_count))
                )
                detected = _detect("\n".join(parts))
    except Exception:  # noqa: BLE001 -- arbitrary PDF parser failures allow manual entry
        page_count = None
    return ManualInspectResponse(
        sha256=sha256,
        page_count=page_count,
        matches_baseline=baseline is not None,
        detected=detected,
    )
