"""Document retention (BRD §23).

- After a download is fully sent, that document is deleted: its original, working
  and export folders, and its database rows.
- A cleanup job runs every `cleanup_interval_minutes`. It deletes documents with no
  activity for more than `retention_minutes`. Activity is the upload, any change to the
  document, and the editor's heartbeat, which it sends while the document is open.
  So a document stays as long as the user keeps it open in the editor.
  (A downloaded document is already gone, so every document left is undownloaded.)
"""

from __future__ import annotations

import asyncio
import logging
import shutil
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.core.jobs import JobRunner, get_job_runner
from app.models.document import Document, DocumentPage, EditOperation, ExportJob, TextBlock

logger = logging.getLogger(__name__)


def _storage_roots(settings: Settings) -> tuple[Path, Path, Path]:
    return settings.originals_dir, settings.working_dir, settings.exports_dir


def remove_document_files(settings: Settings, document_id: uuid.UUID) -> None:
    for root in _storage_roots(settings):
        shutil.rmtree(root / str(document_id), ignore_errors=True)


async def delete_document(db: AsyncSession, document_id: uuid.UUID, settings: Settings | None = None) -> None:
    """Hard-delete one document: database rows first, then its storage folders."""
    settings = settings or get_settings()
    # Children first, so this works whether or not the database enforces ON DELETE CASCADE.
    for model in (EditOperation, ExportJob, TextBlock, DocumentPage):
        await db.execute(delete(model).where(model.document_id == document_id))
    await db.execute(delete(Document).where(Document.id == document_id))
    await db.commit()
    remove_document_files(settings, document_id)


async def touch_document(db: AsyncSession, document_id: uuid.UUID) -> bool:
    """Record activity on a document so the cleanup keeps it. Returns False if it no longer exists."""
    result = await db.execute(
        update(Document).where(Document.id == document_id).values(updated_at=func.now())
    )
    await db.commit()
    return result.rowcount > 0


async def delete_after_download(
    document_id: uuid.UUID,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    settings: Settings | None = None,
) -> None:
    """Background task run by the download endpoint once the file has been fully sent."""
    if session_factory is None:
        from app.core.database import AsyncSessionLocal

        session_factory = AsyncSessionLocal
    try:
        async with session_factory() as db:
            await delete_document(db, document_id, settings)
        logger.info("Deleted document %s after download", document_id)
    except Exception:  # noqa: BLE001 — the cleanup job retries later
        logger.exception("Could not delete document %s after download", document_id)


def _as_utc(value: datetime) -> datetime:
    # SQLite returns naive UTC timestamps; PostgreSQL returns aware ones.
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


async def cleanup_expired(
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    settings: Settings | None = None,
    runner: JobRunner | None = None,
    now: datetime | None = None,
) -> int:
    """Delete documents with no activity for more than `retention_minutes`. Returns how many were deleted."""
    if session_factory is None:
        from app.core.database import AsyncSessionLocal

        session_factory = AsyncSessionLocal
    settings = settings or get_settings()
    runner = runner or get_job_runner()
    cutoff = (now or datetime.now(UTC)) - timedelta(minutes=settings.retention_minutes)

    deleted = 0
    async with session_factory() as db:
        rows = (await db.execute(select(Document.id, Document.created_at, Document.updated_at))).all()
        known_ids = {row.id for row in rows}
        for document_id, created_at, updated_at in rows:
            times = [_as_utc(t) for t in (created_at, updated_at) if t is not None]
            if not times or max(times) >= cutoff:
                continue  # active within the retention window
            if runner.is_busy(document_id):
                continue  # still being processed; the next run picks it up
            try:
                await delete_document(db, document_id, settings)
                deleted += 1
            except Exception:  # noqa: BLE001
                await db.rollback()
                logger.exception("Cleanup could not delete document %s", document_id)

    _remove_orphan_folders(settings, known_ids, cutoff)
    if deleted:
        logger.info("Retention cleanup deleted %d document(s)", deleted)
    return deleted


def _remove_orphan_folders(settings: Settings, known_ids: set[uuid.UUID], cutoff: datetime) -> None:
    """Remove document folders with no database row (for example after a failed delete or a crash)."""
    for root in _storage_roots(settings):
        if not root.exists():
            continue
        for child in root.iterdir():
            if not child.is_dir():
                continue
            try:
                document_id = uuid.UUID(child.name)
            except ValueError:
                continue  # not a document folder
            if document_id in known_ids:
                continue
            modified = datetime.fromtimestamp(child.stat().st_mtime, UTC)
            if modified < cutoff:
                shutil.rmtree(child, ignore_errors=True)


async def run_cleanup_loop(settings: Settings | None = None) -> None:
    """Run the cleanup now and then every `cleanup_interval_minutes` until cancelled."""
    settings = settings or get_settings()
    interval = max(60, settings.cleanup_interval_minutes * 60)
    while True:
        try:
            await cleanup_expired(settings=settings)
        except Exception:  # noqa: BLE001 — keep the loop alive
            logger.exception("Retention cleanup failed")
        await asyncio.sleep(interval)
