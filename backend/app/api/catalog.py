from __future__ import annotations

from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from .. import audit
from ..engine.guard import validate_sql
from ..engine.semantic import load_catalog
from ..models import (
    DataSource,
    GlossaryTerm,
    MetricDefinition,
    Relationship,
)
from ..schemas import (
    GlossaryOut,
    MetricCreate,
    MetricOut,
    RelationshipOut,
    StatusUpdate,
)
from ..security import Auth, Db
from ..serializers import glossary_out, metric_out, relationship_out

router = APIRouter(prefix="/api/v1/semantic-models", tags=["catalog"])


@router.get("")
def get_catalog(auth: Auth, db: Db, source_id: str | None = None) -> dict:
    metrics_query = select(MetricDefinition).where(MetricDefinition.tenant_id == auth.tenant_id)
    if source_id:
        metrics_query = metrics_query.where(MetricDefinition.source_id == source_id)
    metrics = db.execute(metrics_query.order_by(MetricDefinition.business_name)).scalars().all()

    terms = (
        db.execute(select(GlossaryTerm).where(GlossaryTerm.tenant_id == auth.tenant_id).order_by(GlossaryTerm.term))
        .scalars()
        .all()
    )
    relationships_query = select(Relationship).where(Relationship.tenant_id == auth.tenant_id)
    if source_id:
        relationships_query = relationships_query.where(Relationship.source_id == source_id)
    relationships = db.execute(relationships_query).scalars().all()

    return {
        "metrics": [metric_out(metric).model_dump() for metric in metrics],
        "glossary": [glossary_out(term).model_dump() for term in terms],
        "relationships": [relationship_out(item).model_dump() for item in relationships],
    }


@router.post("/metrics", response_model=MetricOut, status_code=201)
def create_metric(payload: MetricCreate, auth: Auth, db: Db) -> MetricOut:
    auth.require("manage_catalog")
    source = db.get(DataSource, payload.source_id)
    if source is None or source.tenant_id != auth.tenant_id:
        raise HTTPException(status_code=404, detail={"code": "SOURCE_NOT_FOUND", "message": "Source not found."})
    if (
        db.execute(
            select(MetricDefinition).where(
                MetricDefinition.tenant_id == auth.tenant_id,
                MetricDefinition.source_id == source.id,
                MetricDefinition.key == payload.key,
            )
        )
        .scalars()
        .first()
    ):
        raise HTTPException(
            status_code=409,
            detail={"code": "METRIC_EXISTS", "message": "A metric with that key already exists."},
        )

    catalog = load_catalog(db, auth.tenant_id, source)
    probe_sql = f"SELECT {payload.expression} AS metric_value FROM {payload.from_sql} LIMIT 1"
    validation = validate_sql(probe_sql, source.dialect, catalog.objects, max_rows=1)
    if not validation.ok:
        raise HTTPException(
            status_code=422,
            detail={
                "code": validation.code,
                "message": f"The metric definition is not valid: {validation.reason}",
            },
        )

    metric = MetricDefinition(
        tenant_id=auth.tenant_id,
        source_id=source.id,
        key=payload.key,
        business_name=payload.business_name,
        description=payload.description,
        synonyms=payload.synonyms,
        dialect=source.dialect,
        from_sql=payload.from_sql,
        expression=payload.expression,
        time_column=payload.time_column,
        status_column=payload.status_column,
        dimensions=payload.dimensions,
        default_filters=payload.default_filters,
        filter_values={},
        parameters={},
        unit=payload.unit,
        owner=payload.owner,
        status="draft",
        version=1,
    )
    db.add(metric)
    audit.record(db, auth, "metric.created", "metric", metric.key, detail={"source_id": source.id})
    db.commit()
    return metric_out(metric)


@router.patch("/metrics/{metric_id}", response_model=MetricOut)
def update_metric_status(metric_id: str, payload: StatusUpdate, auth: Auth, db: Db) -> MetricOut:
    auth.require("manage_catalog")
    metric = db.get(MetricDefinition, metric_id)
    if metric is None or metric.tenant_id != auth.tenant_id:
        raise HTTPException(status_code=404, detail={"code": "METRIC_NOT_FOUND", "message": "Metric not found."})
    previous = metric.status
    metric.status = payload.status
    if payload.status == "approved" and previous != "approved":
        metric.version += 1
    audit.record(
        db,
        auth,
        "metric.status_changed",
        "metric",
        metric.id,
        detail={"from": previous, "to": payload.status, "version": metric.version},
    )
    db.commit()
    return metric_out(metric)


@router.patch("/glossary/{term_id}", response_model=GlossaryOut)
def update_term_status(term_id: str, payload: StatusUpdate, auth: Auth, db: Db) -> GlossaryOut:
    auth.require("manage_catalog")
    term = db.get(GlossaryTerm, term_id)
    if term is None or term.tenant_id != auth.tenant_id:
        raise HTTPException(status_code=404, detail={"code": "TERM_NOT_FOUND", "message": "Term not found."})
    previous = term.status
    term.status = payload.status
    if payload.status == "approved" and previous != "approved":
        term.version += 1
    audit.record(
        db,
        auth,
        "glossary.status_changed",
        "glossary_term",
        term.id,
        detail={"from": previous, "to": payload.status},
    )
    db.commit()
    return glossary_out(term)


@router.patch("/relationships/{relationship_id}", response_model=RelationshipOut)
def approve_relationship(relationship_id: str, payload: StatusUpdate, auth: Auth, db: Db) -> RelationshipOut:
    auth.require("manage_catalog")
    relationship = db.get(Relationship, relationship_id)
    if relationship is None or relationship.tenant_id != auth.tenant_id:
        raise HTTPException(
            status_code=404,
            detail={"code": "RELATIONSHIP_NOT_FOUND", "message": "Relationship not found."},
        )
    relationship.approval_status = payload.status
    audit.record(
        db,
        auth,
        "relationship.status_changed",
        "relationship",
        relationship.id,
        detail={"to": payload.status},
    )
    db.commit()
    return relationship_out(relationship)
