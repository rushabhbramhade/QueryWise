from __future__ import annotations

import uuid
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, UploadFile

from .. import audit, jobs
from ..config import get_settings
from ..models import Job
from ..schemas import JobOut
from ..security import Auth, Db

router = APIRouter(prefix="/api/v1", tags=["files"])

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
ALLOWED_SUFFIXES = {".csv", ".xlsx"}


@router.post("/files/imports", response_model=JobOut, status_code=202)
async def import_file(auth: Auth, db: Db, file: UploadFile = File(...)) -> JobOut:
    auth.require("manage_sources")
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in ALLOWED_SUFFIXES:
        raise HTTPException(
            status_code=415,
            detail={
                "code": "UNSUPPORTED_FILE_TYPE",
                "message": "Upload a CSV or XLSX file.",
            },
        )

    settings = get_settings()
    uploads = settings.storage_dir / "uploads"
    uploads.mkdir(parents=True, exist_ok=True)
    stored = uploads / f"{uuid.uuid4().hex}{suffix}"
    total = 0
    with stored.open("wb") as handle:
        while chunk := await file.read(1024 * 1024):
            total += len(chunk)
            if total > MAX_UPLOAD_BYTES:
                handle.close()
                stored.unlink(missing_ok=True)
                raise HTTPException(
                    status_code=413,
                    detail={
                        "code": "FILE_TOO_LARGE",
                        "message": "The file exceeds the 10 MB import limit.",
                    },
                )
            handle.write(chunk)

    job = Job(
        tenant_id=auth.tenant_id,
        kind="file_import",
        status="queued",
        result={"filename": file.filename, "size_bytes": total},
        created_by=auth.user.id,
    )
    db.add(job)
    db.commit()

    jobs.schedule(
        job.id,
        jobs.import_file(job.id, auth.tenant_id, auth.user.id, file.filename or stored.name, stored),
    )
    audit.record(
        db,
        auth,
        "file.import_started",
        "job",
        job.id,
        detail={"filename": file.filename, "size_bytes": total},
    )
    db.commit()
    return JobOut.model_validate(job)
