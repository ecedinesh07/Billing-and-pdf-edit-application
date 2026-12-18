import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import Settings
from app.core.database import Base
from app.core.jobs import JobRunner
from app.models.document import Document, DocumentPage, EditOperation, ExportJob, OperationType, TextBlock
from app.services.retention_service import cleanup_expired, delete_after_download, touch_document


@pytest_asyncio.fixture
async def env(tmp_path: Path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{(tmp_path / 'test.db').as_posix()}")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    settings = Settings(storage_root=tmp_path / "storage", retention_minutes=30)
    for root in (settings.originals_dir, settings.working_dir, settings.exports_dir):
        root.mkdir(parents=True)
    yield async_sessionmaker(engine, expire_on_commit=False), settings
    await engine.dispose()


async def _add_document(session_factory, settings: Settings, created_at: datetime) -> uuid.UUID:
    doc_id = uuid.uuid4()
    async with session_factory() as db:
        db.add(
            Document(
                id=doc_id,
                original_filename="a.pdf",
                mime_type="application/pdf",
                original_storage_key=f"{doc_id}/a.pdf",
                created_at=created_at,
                updated_at=created_at,
            )
        )
        await db.flush()
        page = DocumentPage(document_id=doc_id, page_number=1, width=100, height=100)
        db.add(page)
        await db.flush()
        block = TextBlock(document_id=doc_id, page_id=page.id, text="hi", x=0, y=0, width=1, height=1)
        db.add(block)
        await db.flush()
        db.add(EditOperation(document_id=doc_id, page_id=page.id, block_id=block.id, operation_type=OperationType.REPLACE_TEXT))
        db.add(ExportJob(document_id=doc_id, output_format="pdf", status="COMPLETED"))
        await db.commit()
    for root in (settings.originals_dir, settings.working_dir, settings.exports_dir):
        (root / str(doc_id)).mkdir()
        (root / str(doc_id) / "file.bin").write_bytes(b"x")
    return doc_id


async def _count_rows(session_factory, doc_id: uuid.UUID) -> int:
    total = 0
    async with session_factory() as db:
        for model in (EditOperation, ExportJob, TextBlock, DocumentPage):
            total += (await db.execute(select(func.count()).select_from(model).where(model.document_id == doc_id))).scalar_one()
        total += (await db.execute(select(func.count()).select_from(Document).where(Document.id == doc_id))).scalar_one()
    return total


def _folders_exist(settings: Settings, doc_id: uuid.UUID) -> list[bool]:
    return [(root / str(doc_id)).exists() for root in (settings.originals_dir, settings.working_dir, settings.exports_dir)]


@pytest.mark.asyncio
async def test_delete_after_download_removes_rows_and_files(env):
    session_factory, settings = env
    doc_id = await _add_document(session_factory, settings, datetime.now(UTC))

    await delete_after_download(doc_id, session_factory, settings)

    assert await _count_rows(session_factory, doc_id) == 0
    assert _folders_exist(settings, doc_id) == [False, False, False]


@pytest.mark.asyncio
async def test_cleanup_removes_only_documents_older_than_retention(env):
    session_factory, settings = env
    now = datetime.now(UTC)
    old_id = await _add_document(session_factory, settings, now - timedelta(minutes=31))
    recent_id = await _add_document(session_factory, settings, now - timedelta(minutes=29))

    deleted = await cleanup_expired(session_factory, settings, JobRunner(3, 1), now=now)

    assert deleted == 1
    assert await _count_rows(session_factory, old_id) == 0
    assert _folders_exist(settings, old_id) == [False, False, False]
    assert await _count_rows(session_factory, recent_id) == 5
    assert _folders_exist(settings, recent_id) == [True, True, True]


@pytest.mark.asyncio
async def test_cleanup_skips_document_being_processed(env):
    session_factory, settings = env
    now = datetime.now(UTC)
    doc_id = await _add_document(session_factory, settings, now - timedelta(minutes=45))
    runner = JobRunner(3, 1)

    with runner.document_busy(doc_id):
        assert await cleanup_expired(session_factory, settings, runner, now=now) == 0
    assert await _count_rows(session_factory, doc_id) == 5

    assert await cleanup_expired(session_factory, settings, runner, now=now) == 1


@pytest.mark.asyncio
async def test_cleanup_removes_orphan_folders_but_keeps_other_files(env):
    session_factory, settings = env
    orphan = settings.working_dir / str(uuid.uuid4())
    orphan.mkdir()
    keep = settings.working_dir / ".gitkeep"
    keep.write_text("")

    await cleanup_expired(session_factory, settings, JobRunner(3, 1), now=datetime.now(UTC) + timedelta(hours=1))

    assert not orphan.exists()
    assert keep.exists()


@pytest.mark.asyncio
async def test_cleanup_keeps_old_upload_that_is_still_being_edited(env):
    session_factory, settings = env
    doc_id = await _add_document(session_factory, settings, datetime.now(UTC) - timedelta(hours=2))

    async with session_factory() as db:
        assert await touch_document(db, doc_id)  # editor heartbeat

    assert await cleanup_expired(session_factory, settings, JobRunner(3, 1)) == 0
    assert await _count_rows(session_factory, doc_id) == 5
    assert _folders_exist(settings, doc_id) == [True, True, True]

    # Once the editor stops sending heartbeats, the document expires after the retention window.
    later = datetime.now(UTC) + timedelta(minutes=31)
    assert await cleanup_expired(session_factory, settings, JobRunner(3, 1), now=later) == 1


@pytest.mark.asyncio
async def test_touch_reports_missing_document(env):
    session_factory, _ = env
    async with session_factory() as db:
        assert not await touch_document(db, uuid.uuid4())
