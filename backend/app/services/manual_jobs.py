import asyncio
from collections import defaultdict
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory

from sqlalchemy import select, update
from tuagent.manual.importer import import_manual
from tuagent.manual.vectors import (
    VECTOR_FILENAME,
    OllamaEmbedder,
    VectorError,
    build_vectors,
)

from app.core.security import utc_now
from app.models.tables import Manual, ManualJob

from .manual_storage import (
    copy_index,
    edition_for,
    pdf_path,
    publish,
    published_entries_valid,
    scope_dir,
)


def same_scope(scope, owner_id):
    if scope == "global":
        return Manual.scope == "global"
    return (Manual.scope == "private") & (Manual.owner_id == owner_id)


async def vector_status(db, manual, enabled):
    await db.execute(
        update(Manual)
        .where(
            same_scope(manual.scope, manual.owner_id), Manual.indexed_entries_count > 0
        )
        .values(has_vectors=enabled)
    )


class ManualJobRunner:
    def __init__(
        self,
        settings,
        sessions,
        *,
        importer=import_manual,
        vector_builder=partial(build_vectors, batch_size=4),
    ):
        self.settings = settings
        self.sessions = sessions
        self.importer = importer
        self.vector_builder = vector_builder
        self.embedder = (
            # Long passages need the SDK build timeout. Queries keep 10 s.
            OllamaEmbedder(
                settings.ollama_base_url, settings.embedding_model, timeout=90
            )
            if settings.ollama_base_url and settings.embedding_model
            else None
        )
        self.locks = defaultdict(asyncio.Lock)
        self.admissions = asyncio.Lock()
        self.tasks = {}

    def directory(self, manual):
        return scope_dir(self.settings.storage_dir, manual.scope, manual.owner_id)

    def submit(self, job, manual, vectors):
        task = asyncio.create_task(self.run(job.id, self.directory(manual), vectors))
        self.tasks[job.id] = task
        task.add_done_callback(lambda _: self.tasks.pop(job.id, None))

    async def shutdown(self):
        await asyncio.gather(*list(self.tasks.values()))

    async def run(self, job_id, directory, vectors):
        index = directory / "index"
        async with self.locks[index], self.sessions() as db:
            try:
                job = await db.get(ManualJob, job_id)
                if job is None:  # Deleted while waiting for this index.
                    return
                manual = await db.get(Manual, job.manual_id)
                manual.status = "indexing"
                job.status, job.progress_pct, job.started_at = "parsing", 20, utc_now()
                await db.commit()
                edition = edition_for(manual, self.settings.public_api_base_url)
                pages = (
                    (manual.page_start, manual.page_end) if manual.page_start else None
                )
                index.mkdir(parents=True, exist_ok=True)
                with TemporaryDirectory(dir=directory) as temp:
                    stage = Path(temp)
                    await asyncio.to_thread(copy_index, index, stage)
                    job.status, job.progress_pct = "indexing", 60
                    await db.commit()
                    report = await asyncio.to_thread(
                        self.importer,
                        pdf_path(directory, manual.id),
                        stage,
                        edition,
                        pages=pages,
                        expected_sha256=manual.sha256,
                    )
                    embedded = bool(vectors and self.embedder is not None)
                    if embedded:
                        job.status, job.progress_pct = "embedding", 80
                        await db.commit()
                        await asyncio.to_thread(
                            self.vector_builder, stage, self.embedder
                        )
                        if not (stage / VECTOR_FILENAME).is_file():
                            raise VectorError("vector_cache_missing", "向量文件未生成")
                    await vector_status(db, manual, embedded)
                    manual.indexed_entries_count = report["entries"]
                    manual.status, manual.has_vectors, manual.error_message = (
                        "ready",
                        embedded,
                        None,
                    )
                    job.status, job.progress_pct, job.finished_at = (
                        "succeeded",
                        100,
                        utc_now(),
                    )
                    job.log_summary = (
                        f"条目数 {report['entries']}，has_vectors={embedded}"
                    )
                    if not embedded:
                        job.log_summary += (
                            "，未配置向量服务" if vectors else "，仅重建规则索引"
                        )
                    async with publish(index, stage):
                        await db.commit()
            except Exception as exc:  # noqa: BLE001 -- persist failures from injected SDK workers
                await db.rollback()
                job = await db.get(ManualJob, job_id)
                if job is None:
                    return
                message = f"{type(exc).__name__}: {exc}"[:1000]
                if isinstance(exc, VectorError):
                    message = f"向量构建失败（{exc.reason}）"
                elif isinstance(exc, OSError):
                    message = "文件读写失败，请检查存储空间及文件访问权限"
                job.status, job.error_message, job.finished_at = (
                    "failed",
                    message,
                    utc_now(),
                )
                manual = await db.get(Manual, job.manual_id)
                if manual.indexed_entries_count and not await asyncio.to_thread(
                    published_entries_valid, directory, manual
                ):
                    manual.indexed_entries_count = 0
                    manual.has_vectors = False
                if not (index / VECTOR_FILENAME).is_file():
                    await vector_status(db, manual, False)
                manual.status, manual.error_message = "failed", message
                await db.commit()

    async def retire_interrupted(self, db, manual):
        # A process restart can leave an unfinished job. Allow a fresh rebuild.
        rows = await db.scalars(
            select(ManualJob).where(
                ManualJob.manual_id == manual.id,
                ManualJob.status.notin_(["failed", "succeeded"]),
            )
        )
        for job in rows:
            if job.id in self.tasks:
                return False
            job.status, job.finished_at = "failed", utc_now()
            job.error_message = "上次建库进程已中断"
        return True
