from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.background import BackgroundTask

from app.core.database import get_db
from app.services.export_service import ExportService
from app.services.retention_service import delete_after_download

router = APIRouter(prefix="/documents/{document_id}/exports", tags=["exports"])


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_export(
    document_id: UUID,
    output_format: str | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
) -> dict:
    service = ExportService(db)
    try:
        job = await service.export(document_id, output_format)
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    return {
        "export_id": str(job.id),
        "document_id": str(document_id),
        "status": job.status,
        "output_format": job.output_format,
        "error_message": job.error_message,
    }


@router.get("/{export_id}/download")
async def download_export(
    document_id: UUID,
    export_id: UUID,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> FileResponse:
    """Send the exported file, then delete the document (BRD §23).

    The background task runs only after the whole file has been sent. If the client
    disconnects mid-way, it does not run and the 30-minute cleanup removes the document.
    A partial (Range) request does not trigger the delete.
    """
    service = ExportService(db)
    try:
        job = await service.get_job(document_id, export_id)
        path = service.resolve_export_file(job)
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    full_download = request.method == "GET" and "range" not in request.headers
    background = BackgroundTask(delete_after_download, document_id) if full_download else None
    return FileResponse(path, filename=path.name, background=background)
