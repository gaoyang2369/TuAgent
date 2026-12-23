import asyncio
import os
from pathlib import Path, PureWindowsPath
from tempfile import TemporaryDirectory

from sqlalchemy import func, or_, select

from app.core.errors import AppError, not_found
from app.core.security import utc_now
from app.models.tables import Manual, ManualJob, User
from app.schemas.manuals import JobInfo, ManualInfo, ResolvedManualInfo

from .manual_baseline import (
    SHA256,
    baseline_entries,
    baseline_files,
    inspect_pdf_metadata,
)
from .manual_jobs import same_scope, vector_status
from .manual_storage import pdf_path, publish, remove_from_index, save_upload, scope_dir
from .permission_service import CAPABILITIES


def visible(user):
    if "manual:manage_private" not in CAPABILITIES[user.role]:
        return Manual.scope == "global"
    return or_(Manual.scope == "global", same_scope("private", user.id))


async def visible_references(sessions, user_id, references):
    """Check all returned (source, digest) pairs against one fresh session."""
    if not references:
        return set()
    async with sessions() as db:
        user = await db.get(User, user_id)
        if user is None or not user.is_active:
            return set()
        allowed = {ref for ref in references if ref[0] == "baseline"}
        digests = {digest for source, digest in references if source != "baseline"}
        if digests:
            rows = await db.execute(
                select(Manual.scope, Manual.sha256).where(
                    visible(user),
                    Manual.indexed_entries_count > 0,
                    Manual.sha256.in_(digests),
                )
            )
            allowed.update(rows.tuples())
        return allowed


def authorize_write(scope, user):
    if "manual:manage_private" not in CAPABILITIES[user.role]:
        raise AppError(403, "FORBIDDEN", "游客仅可读取全局手册")
    if scope == "global" and "manual:manage_global" not in CAPABILITIES[user.role]:
        raise AppError(403, "FORBIDDEN", "全局手册仅管理员可修改")


async def _preferred_manuals(db, stmt):
    rows = (await db.scalars(stmt.order_by(Manual.created_at.desc(), Manual.id))).all()
    return [row for row in rows if row.status == "ready"] or rows


def _resolved_manual(manual, canonical=None):
    return ResolvedManualInfo(
        id=manual.id,
        source="manual",
        matched_by="sha256" if canonical else "metadata",
        file_path=f"/manuals/{manual.id}/file",
        file_name=manual.file_name,
        document_number=manual.document_number,
        edition=manual.edition,
        canonical_document_number=(canonical or manual).document_number,
        canonical_edition=(canonical or manual).edition,
        language=manual.language,
        scope=manual.scope,
        status=manual.status,
    )


async def resolve(db, user, settings, document_number, edition):
    doc, ed = document_number.casefold(), edition.casefold()
    visible_manuals = select(Manual).where(visible(user))
    exact = visible_manuals.where(func.lower(Manual.document_number) == doc)
    if ed:
        exact = exact.where(func.lower(Manual.edition) == ed)
    rows = await _preferred_manuals(db, exact)
    if rows:
        return {"items": [_resolved_manual(row) for row in rows]}

    matches = {
        entry.sha256: entry.metadata
        for entry in await asyncio.to_thread(baseline_entries, settings)
        if entry.metadata.document_number.casefold() == doc
        and (not ed or entry.metadata.edition.casefold() == ed)
    }
    if not matches:
        return {"items": []}
    rows = await _preferred_manuals(
        db, visible_manuals.where(Manual.sha256.in_(matches.keys()))
    )
    if rows:
        return {"items": [_resolved_manual(row, matches[row.sha256]) for row in rows]}

    files = await asyncio.to_thread(baseline_files, settings)
    return {
        "items": [
            ResolvedManualInfo(
                id=f"baseline:{digest[:16]}",
                source="baseline",
                matched_by="baseline",
                file_path=f"/manuals/baseline/{digest}/file",
                file_name=files[digest].file_name,
                document_number=metadata.document_number,
                edition=metadata.edition,
                canonical_document_number=metadata.document_number,
                canonical_edition=metadata.edition,
                language=metadata.language,
                scope="global",
                status="ready",
            )
            for digest, metadata in matches.items()
            if digest in files
        ]
    }


def get_baseline_file(settings, sha256):
    if SHA256.fullmatch(sha256) and any(
        e.sha256 == sha256 for e in baseline_entries(settings)
    ):
        file = baseline_files(settings).get(sha256)
        if file:
            return file
    raise not_found()


async def get(db, user, manual_id, *, write=False):
    if write:
        authorize_write("private", user)
    manual = await db.scalar(
        select(Manual)
        .where(Manual.id == manual_id, visible(user))
        .execution_options(populate_existing=True)
    )
    if manual is None:
        raise not_found()
    if write:
        authorize_write(manual.scope, user)
    return manual


def jobs_query(manual_id):
    return (
        select(ManualJob)
        .where(ManualJob.manual_id == manual_id)
        .order_by(ManualJob.created_at.desc(), ManualJob.id.desc())
    )


def summary(manual, job):
    result = ManualInfo.model_validate(manual)
    result.latest_job = JobInfo.model_validate(job) if job else None
    return result


async def list_manuals(db, user, page, page_size, scope, status, device_series, q):
    stmt = select(Manual).where(visible(user))
    for column, value in (
        (Manual.scope, scope),
        (Manual.status, status),
        (Manual.device_series, device_series),
    ):
        if value:
            stmt = stmt.where(column == value)
    if q:
        stmt = stmt.where(
            or_(
                *(
                    col.icontains(q, autoescape=True)
                    for col in (
                        Manual.file_name,
                        Manual.document_number,
                        Manual.edition,
                    )
                )
            )
        )
    total = await db.scalar(stmt.with_only_columns(func.count(Manual.id)))
    latest = (
        jobs_query(Manual.id)
        .with_only_columns(ManualJob.id)
        .correlate(Manual)
        .limit(1)
        .scalar_subquery()
    )
    rows = await db.execute(
        stmt.add_columns(ManualJob)
        .outerjoin(ManualJob, ManualJob.id == latest)
        .order_by(Manual.created_at.desc(), Manual.id)
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    return {
        "items": [summary(m, j) for m, j in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


async def create_job(db, manual, user):
    manual.status, manual.error_message = "pending", None
    job = ManualJob(manual_id=manual.id, user_id=user.id, created_at=utc_now())
    db.add(job)
    await db.flush()
    await db.refresh(job)
    await db.refresh(manual)
    return job


def accepted(manual, job):
    return {
        "manual_id": manual.id,
        "job_id": job.id,
        "manual": summary(manual, job),
        "job": JobInfo.model_validate(job),
    }


def _pdf_name(filename):
    name = PureWindowsPath(filename or "").name
    if len(name) > 255 or not name.lower().endswith(".pdf"):
        raise AppError(400, "VALIDATION_ERROR", "请上传扩展名为 .pdf 的文件")
    return name


def _inspect_upload(file, settings):
    with TemporaryDirectory() as directory:
        path, _, digest = save_upload(
            file, Path(directory), settings.max_manual_upload_bytes
        )
        try:
            return inspect_pdf_metadata(path, digest, settings)
        finally:
            path.unlink(missing_ok=True)


async def inspect(db, user, settings, file):
    authorize_write("private", user)
    _pdf_name(file.filename)
    result = await asyncio.to_thread(_inspect_upload, file.file, settings)
    scopes = await db.scalars(
        select(Manual.scope)
        .where(visible(user), Manual.sha256 == result.sha256)
        .distinct()
        .order_by(Manual.scope)
    )
    result.duplicate_scopes = list(scopes)
    return result


async def upload(db, user, runner, file, scope, edition, vectors, manual_id):
    authorize_write(scope, user)
    name = _pdf_name(file.filename)
    root = runner.settings.storage_dir
    directory = scope_dir(root, scope, user.id)
    path = pdf_path(directory, manual_id)
    temp, size, digest = await asyncio.to_thread(
        save_upload, file.file, path.parent, runner.settings.max_manual_upload_bytes
    )
    try:
        async with runner.admissions:
            await (
                db.commit()
            )  # End the transaction used for authentication before checking duplicates.
            duplicate = await db.scalar(
                select(Manual.id)
                .where(same_scope(scope, user.id), Manual.sha256 == digest)
                .limit(1)
            )
            if duplicate:
                raise AppError(409, "DUPLICATE_RESOURCE", "该作用域中已存在相同 PDF")
            manual = Manual(
                id=manual_id,
                owner_id=user.id,
                scope=scope,
                sha256=digest,
                file_name=name,
                file_size_bytes=size,
                storage_rel_path=path.relative_to(root).as_posix(),
                control_units_json=list(edition.control_units),
                firmware_versions_json=list(edition.firmware_versions),
                **edition.model_dump(
                    exclude={"control_units", "firmware_versions", "source_url"}
                ),
            )
            db.add(manual)
            await db.flush()
            job = await create_job(db, manual, user)
            result = accepted(manual, job)
            os.replace(temp, path)
            try:
                await db.commit()
            except BaseException:
                path.unlink(missing_ok=True)
                raise
            runner.submit(job, manual, vectors)
            return result
    finally:
        temp.unlink(missing_ok=True)


async def rebuild(db, user, manual_id, runner, vectors):
    async with runner.admissions:
        await db.commit()
        manual = await get(db, user, manual_id, write=True)
        if not await runner.retire_interrupted(db, manual):
            raise AppError(409, "MANUAL_JOB_ACTIVE", "已有建库任务执行中")
        job = await create_job(db, manual, user)
        result = accepted(manual, job)
        await db.commit()
        runner.submit(job, manual, vectors)
        return result


async def delete(db, user, manual_id, runner):
    manual = await get(db, user, manual_id, write=True)
    directory = runner.directory(manual)
    index = directory / "index"
    async with runner.locks[index], runner.admissions:
        await db.commit()
        manual = await get(db, user, manual_id, write=True)
        directory.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=directory) as temp:
            stage = Path(temp)
            changed = await asyncio.to_thread(
                remove_from_index, index, stage, manual.sha256
            )
            if changed:
                await vector_status(db, manual, False)
            await db.delete(manual)
            async with publish(
                index,
                stage,
                remove_pdf=pdf_path(directory, manual.id),
                update_index=changed,
            ):
                await db.commit()
