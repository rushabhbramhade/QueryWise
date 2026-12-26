"""Saved reports: server-side storage so a saved answer survives a browser change.

A report is a pointer to a delivered query plus a title and description. It never stores a
copy of the rows, so a report always reflects the governed answer it points at.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Response
from sqlalchemy import select

from .. import audit
from ..models import DataSource, QueryExecution, QueryRequest, SavedReport, User
from ..schemas import ReportCreate, ReportOut, ReportUpdate
from ..security import Auth, Db
from ..serializers import answer_kind_for

router = APIRouter(prefix="/api/v1/reports", tags=["reports"])


def _report_out(db: Db, report: SavedReport) -> ReportOut:
    query = db.get(QueryRequest, report.query_id)
    source = db.get(DataSource, query.source_id) if query and query.source_id else None
    owner = db.get(User, report.user_id)
    row_count = None
    if query is not None:
        execution = (
            db.execute(select(QueryExecution).where(QueryExecution.query_id == query.id)).scalars().first()
        )
        row_count = execution.row_count if execution else None
    return ReportOut(
        id=report.id,
        query_id=report.query_id,
        title=report.title,
        description=report.description,
        question=query.question if query else "",
        answer=query.answer if query else None,
        answer_kind=answer_kind_for(query) if query else None,
        state=query.state if query else "DELETED",
        source_name=source.name if source else None,
        row_count=row_count,
        owner_name=owner.name if owner else None,
        created_at=report.created_at,
        updated_at=report.updated_at,
    )


@router.get("", response_model=list[ReportOut])
def list_reports(auth: Auth, db: Db) -> list[ReportOut]:
    reports = (
        db.execute(
            select(SavedReport)
            .where(SavedReport.tenant_id == auth.tenant_id)
            .order_by(SavedReport.created_at.desc())
        )
        .scalars()
        .all()
    )
    return [_report_out(db, report) for report in reports]


@router.post("", response_model=ReportOut, status_code=201)
def create_report(payload: ReportCreate, auth: Auth, db: Db) -> ReportOut:
    query = db.get(QueryRequest, payload.query_id)
    if query is None or query.tenant_id != auth.tenant_id:
        raise HTTPException(status_code=404, detail={"code": "QUERY_NOT_FOUND", "message": "Query not found."})
    if query.state != "DELIVERED":
        raise HTTPException(
            status_code=409,
            detail={
                "code": "QUERY_NOT_SAVEABLE",
                "message": "Only a delivered answer can be saved as a report.",
            },
        )
    duplicate = db.execute(
        select(SavedReport).where(
            SavedReport.tenant_id == auth.tenant_id,
            SavedReport.query_id == query.id,
            SavedReport.user_id == auth.user.id,
        )
    ).scalars().first()
    if duplicate is not None:
        raise HTTPException(
            status_code=409,
            detail={"code": "REPORT_EXISTS", "message": "That answer is already saved as a report."},
        )
    report = SavedReport(
        tenant_id=auth.tenant_id,
        query_id=query.id,
        title=payload.title,
        description=payload.description,
        user_id=auth.user.id,
    )
    db.add(report)
    audit.record(db, auth, "report.created", "report", report.id, detail={"query_id": query.id})
    db.commit()
    return _report_out(db, report)


@router.patch("/{report_id}", response_model=ReportOut)
def update_report(report_id: str, payload: ReportUpdate, auth: Auth, db: Db) -> ReportOut:
    report = _get_report(db, auth, report_id)
    if report.user_id != auth.user.id and "manage_workspace" not in auth.permissions:
        raise HTTPException(
            status_code=403,
            detail={"code": "FORBIDDEN", "message": "Only the author or an administrator can edit this report."},
        )
    changed = {}
    for field in ("title", "description"):
        value = getattr(payload, field)
        if value is not None and getattr(report, field) != value:
            changed[field] = True
            setattr(report, field, value)
    audit.record(db, auth, "report.updated", "report", report.id, detail={"fields": sorted(changed)})
    db.commit()
    return _report_out(db, report)


@router.delete("/{report_id}", status_code=204)
def delete_report(report_id: str, auth: Auth, db: Db) -> Response:
    report = _get_report(db, auth, report_id)
    if report.user_id != auth.user.id and "manage_workspace" not in auth.permissions:
        raise HTTPException(
            status_code=403,
            detail={"code": "FORBIDDEN", "message": "Only the author or an administrator can delete this report."},
        )
    audit.record(db, auth, "report.deleted", "report", report.id, detail={"query_id": report.query_id})
    db.delete(report)
    db.commit()
    return Response(status_code=204)


def _get_report(db: Db, auth: Auth, report_id: str) -> SavedReport:
    report = db.get(SavedReport, report_id)
    if report is None or report.tenant_id != auth.tenant_id:
        raise HTTPException(status_code=404, detail={"code": "REPORT_NOT_FOUND", "message": "Report not found."})
    return report
