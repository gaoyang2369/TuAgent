import asyncio
import hashlib
import os
import shutil
import sqlite3
from contextlib import asynccontextmanager, closing
from pathlib import Path
from tempfile import NamedTemporaryFile

from tuagent.manual.contracts import ManualEdition
from tuagent.manual.index import ManualIndexError, read_index, read_manuals
from tuagent.manual.index import _publish as replace_file
from tuagent.manual.vectors import VECTOR_FILENAME

from app.core.errors import AppError

INDEX_NAME = "manuals.sqlite3"


def scope_dir(root, scope, owner_id):
    return (
        root / "manuals" / ("global" if scope == "global" else Path("users") / owner_id)
    )


def pdf_path(directory, manual_id):
    return directory / "pdfs" / f"{manual_id}.pdf"


def save_upload(file, directory, limit):
    directory.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    size = 0
    with NamedTemporaryFile(dir=directory, suffix=".part", delete=False) as out:
        path = Path(out.name)
        try:
            while chunk := file.read(1024 * 1024):
                if size == 0 and not chunk.startswith(b"%PDF-"):
                    raise AppError(400, "VALIDATION_ERROR", "缺少 PDF 文件头")
                size += len(chunk)
                if size > limit:
                    raise AppError(400, "VALIDATION_ERROR", "PDF 超过大小上限")
                digest.update(chunk)
                out.write(chunk)
            if not size:
                raise AppError(400, "VALIDATION_ERROR", "PDF 文件为空")
        except BaseException:
            out.close()
            path.unlink(missing_ok=True)
            raise
    return path, size, digest.hexdigest()


def edition_for(manual, base_url):
    # The SDK resolves G120_SIM queries to the G120 manual family.
    series = manual.device_series
    if series.upper() in {"G120_SIM", "SINAMICS G120"}:
        series = "G120"
    return ManualEdition(
        document_number=manual.document_number,
        edition=manual.edition,
        language=manual.language,
        device_series=series,
        control_units=manual.control_units_json,
        firmware_versions=manual.firmware_versions_json,
        source_url=f"{base_url.rstrip('/')}/api/v1/manuals/{manual.id}/file",
    )


def published_entries_valid(directory, manual):
    """A failed rebuild may keep the previous publication only for the same PDF."""
    try:
        with pdf_path(directory, manual.id).open("rb") as pdf:
            if hashlib.file_digest(pdf, "sha256").hexdigest() != manual.sha256:
                return False
        with read_index(directory / "index") as db:
            return db is not None and any(
                entry.sha256 == manual.sha256 for entry in read_manuals(db)
            )
    except (OSError, ManualIndexError):
        return False


def copy_index(index, staging):
    if (index / INDEX_NAME).is_file():
        shutil.copyfile(index / INDEX_NAME, staging / INDEX_NAME)


def remove_from_index(index, staging, sha256):
    """Edit a private copy of SDK index format v1. Readers keep their snapshot."""
    copy_index(index, staging)
    path = staging / INDEX_NAME
    if not path.exists():
        return False
    with closing(sqlite3.connect(path)) as db, db:
        if db.execute("PRAGMA user_version").fetchone()[0] != 1:
            raise ValueError("Unsupported manual index version")
        db.execute("PRAGMA foreign_keys=ON")
        ids = db.execute("SELECT id FROM manuals WHERE sha256=?", (sha256,)).fetchall()
        for params in ids:
            db.execute(
                "DELETE FROM postings WHERE passage_id IN (SELECT id FROM passages WHERE manual_id=?)",
                params,
            )
            db.execute("DELETE FROM passages WHERE manual_id=?", params)
            db.execute("DELETE FROM entries WHERE manual_id=?", params)
            db.execute("DELETE FROM manuals WHERE id=?", params)
        empty = not db.execute("SELECT 1 FROM manuals LIMIT 1").fetchone()
    if empty:
        path.unlink()
    return bool(ids)


@asynccontextmanager
async def publish(index, staging, *, remove_pdf=None, update_index=True):
    """Keep old files until the business transaction commits, including on Windows."""
    changed = []

    def install():
        index.mkdir(parents=True, exist_ok=True)
        for name in (INDEX_NAME, VECTOR_FILENAME) if update_index else ():
            live, new = index / name, staging / name
            backup = staging / (name + ".previous")
            if new.exists():
                if live.exists():
                    try:
                        os.link(live, backup)
                    except OSError:
                        shutil.copyfile(live, backup)
                replace_file(new, live)
            elif live.exists():
                replace_file(live, backup)
            else:
                continue
            changed.append((live, backup))
        if remove_pdf is not None and remove_pdf.exists():
            backup = staging / "previous.pdf"
            replace_file(remove_pdf, backup)
            changed.append((remove_pdf, backup))

    def restore():
        for live, backup in reversed(changed):
            if backup.exists():
                replace_file(backup, live)
            else:
                live.unlink(missing_ok=True)

    # A cancelled request must not race the publishing thread during rollback.
    work = asyncio.create_task(asyncio.to_thread(install))
    try:
        try:
            await asyncio.shield(work)
        except asyncio.CancelledError:
            await work
            raise
        yield
    except BaseException:
        await asyncio.to_thread(restore)
        raise
