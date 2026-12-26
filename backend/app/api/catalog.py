from __future__ import annotations

from fastapi import APIRouter, HTTPException, Response
from sqlalchemy import func, select

from .. import audit
from ..engine.guard import validate_sql
from ..engine.semantic import load_catalog
from ..models import (
    DataObject,
    DataSource,
    GlossaryTerm,
    MetricDefinition,
    Relationship,
)
from ..schemas import (
    GlossaryCreate,
    GlossaryOut,
    GlossaryUpdate,
    MetricCreate,
    MetricOut,
    MetricUpdate,
    RelationshipCreate,
    RelationshipOut,
    StatusUpdate,
)
from ..security import Auth, Db
from ..serializers import glossary_out, metric_out, relationship_out

router = APIRouter(prefix="/api/v1/semantic-models", tags=["catalog"])


def _get_metric(db: Db, auth: Auth, metric_id: str) -> MetricDefinition:
    metric = db.get(MetricDefinition, metric_id)
    if metric is None or metric.tenant_id != auth.tenant_id:
        raise HTTPException(status_code=404, detail={"code": "METRIC_NOT_FOUND", "message": "Metric not found."})
    return metric


def _get_term(db: Db, auth: Auth, term_id: str) -> GlossaryTerm:
    term = db.get(GlossaryTerm, term_id)
    if term is None or term.tenant_id != auth.tenant_id:
        raise HTTPException(status_code=404, detail={"code": "TERM_NOT_FOUND", "message": "Term not found."})
    return term


def _get_relationship(db: Db, auth: Auth, relationship_id: str) -> Relationship:
    relationship = db.get(Relationship, relationship_id)
    if relationship is None or relationship.tenant_id != auth.tenant_id:
        raise HTTPException(
            status_code=404,
            detail={"code": "RELATIONSHIP_NOT_FOUND", "message": "Relationship not found."},
        )
    return relationship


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
def update_metric(metric_id: str, payload: MetricUpdate, auth: Auth, db: Db) -> MetricOut:
    auth.require("manage_catalog")
    metric = _get_metric(db, auth, metric_id)
    changed = {}
    for field in ("business_name", "description", "owner", "unit", "synonyms"):
        value = getattr(payload, field)
        if value is not None and getattr(metric, field) != value:
            changed[field] = True
            setattr(metric, field, value)
    if changed and metric.status == "approved":
        metric.version += 1
    audit.record(db, auth, "metric.updated", "metric", metric.id, detail={"fields": sorted(changed)})
    db.commit()
    return metric_out(metric)


@router.delete("/metrics/{metric_id}", status_code=204)
def delete_metric(metric_id: str, auth: Auth, db: Db) -> Response:
    auth.require("manage_catalog")
    metric = _get_metric(db, auth, metric_id)
    if metric.status == "approved":
        raise HTTPException(
            status_code=409,
            detail={
                "code": "METRIC_APPROVED",
                "message": "Deprecate an approved metric before deleting it, so past answers stay explainable.",
            },
        )
    audit.record(db, auth, "metric.deleted", "metric", metric.id, detail={"key": metric.key})
    db.delete(metric)
    db.commit()
    return Response(status_code=204)


@router.patch("/metrics/{metric_id}/status", response_model=MetricOut)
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


@router.post("/glossary", response_model=GlossaryOut, status_code=201)
def create_term(payload: GlossaryCreate, auth: Auth, db: Db) -> GlossaryOut:
    auth.require("manage_catalog")
    exists = db.execute(
        select(GlossaryTerm).where(
            GlossaryTerm.tenant_id == auth.tenant_id,
            func.lower(GlossaryTerm.term) == payload.term.lower(),
        )
    ).scalars().first()
    if exists is not None:
        raise HTTPException(
            status_code=409,
            detail={"code": "TERM_EXISTS", "message": f"“{payload.term}” is already in the glossary."},
        )
    if payload.metric_key:
        metric = db.execute(
            select(MetricDefinition).where(
                MetricDefinition.tenant_id == auth.tenant_id, MetricDefinition.key == payload.metric_key
            )
        ).scalars().first()
        if metric is None:
            raise HTTPException(
                status_code=400,
                detail={"code": "METRIC_NOT_FOUND", "message": f"No approved metric {payload.metric_key}."},
            )
    term = GlossaryTerm(
        tenant_id=auth.tenant_id,
        term=payload.term,
        synonyms=payload.synonyms,
        description=payload.description,
        metric_key=payload.metric_key,
        owner=payload.owner,
        status="draft",
        version=1,
    )
    db.add(term)
    audit.record(db, auth, "glossary.created", "glossary_term", term.id, detail={"term": term.term})
    db.commit()
    return glossary_out(term)


@router.patch("/glossary/{term_id}", response_model=GlossaryOut)
def update_term(term_id: str, payload: GlossaryUpdate, auth: Auth, db: Db) -> GlossaryOut:
    auth.require("manage_catalog")
    term = _get_term(db, auth, term_id)
    changed = {}
    for field in ("term", "synonyms", "description", "metric_key", "owner"):
        value = getattr(payload, field)
        if value is not None and getattr(term, field) != value:
            changed[field] = True
            setattr(term, field, value)
    if changed and term.status == "approved":
        term.version += 1  # an approved definition changed, so the version moves
    audit.record(db, auth, "glossary.updated", "glossary_term", term.id, detail={"fields": sorted(changed)})
    db.commit()
    return glossary_out(term)


@router.delete("/glossary/{term_id}", status_code=204)
def delete_term(term_id: str, auth: Auth, db: Db) -> Response:
    auth.require("manage_catalog")
    term = _get_term(db, auth, term_id)
    if term.status == "approved":
        raise HTTPException(
            status_code=409,
            detail={
                "code": "TERM_APPROVED",
                "message": "Archive an approved term before deleting it, so answers that used it stay explainable.",
            },
        )
    audit.record(db, auth, "glossary.deleted", "glossary_term", term.id, detail={"term": term.term})
    db.delete(term)
    db.commit()
    return Response(status_code=204)


@router.patch("/glossary/{term_id}/status", response_model=GlossaryOut)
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


@router.post("/relationships", response_model=RelationshipOut, status_code=201)
def create_relationship(payload: RelationshipCreate, auth: Auth, db: Db) -> RelationshipOut:
    auth.require("manage_catalog")
    source = db.get(DataSource, payload.source_id)
    if source is None or source.tenant_id != auth.tenant_id:
        raise HTTPException(status_code=404, detail={"code": "SOURCE_NOT_FOUND", "message": "Source not found."})
    objects = {
        obj.name.lower(): obj
        for obj in db.execute(
            select(DataObject).where(DataObject.source_id == source.id, DataObject.is_allowed.is_(True))
        ).scalars()
    }
    for name, column in ((payload.left_object, payload.left_column), (payload.right_object, payload.right_column)):
        obj = objects.get(name.lower())
        if obj is None:
            raise HTTPException(
                status_code=400,
                detail={"code": "OBJECT_NOT_IN_SCOPE", "message": f"{name} is not an approved table."},
            )
        if column.lower() not in {item.name.lower() for item in obj.columns if not item.is_excluded}:
            raise HTTPException(
                status_code=400,
                detail={"code": "COLUMN_NOT_IN_SCOPE", "message": f"{name}.{column} is not an approved column."},
            )
    duplicate = db.execute(
        select(Relationship).where(
            Relationship.tenant_id == auth.tenant_id,
            func.lower(Relationship.left_object) == payload.left_object.lower(),
            func.lower(Relationship.left_column) == payload.left_column.lower(),
            func.lower(Relationship.right_object) == payload.right_object.lower(),
            func.lower(Relationship.right_column) == payload.right_column.lower(),
        )
    ).scalars().first()
    if duplicate is not None:
        raise HTTPException(
            status_code=409,
            detail={"code": "RELATIONSHIP_EXISTS", "message": "That join is already declared."},
        )
    relationship = Relationship(
        tenant_id=auth.tenant_id,
        source_id=source.id,
        left_object=objects[payload.left_object.lower()].name,
        left_column=payload.left_column,
        right_object=objects[payload.right_object.lower()].name,
        right_column=payload.right_column,
        cardinality=payload.cardinality,
        origin="declared",
        approval_status="draft",
    )
    db.add(relationship)
    audit.record(
        db,
        auth,
        "relationship.created",
        "relationship",
        relationship.id,
        detail={
            "left": f"{relationship.left_object}.{relationship.left_column}",
            "right": f"{relationship.right_object}.{relationship.right_column}",
        },
    )
    db.commit()
    return relationship_out(relationship)


@router.delete("/relationships/{relationship_id}", status_code=204)
def delete_relationship(relationship_id: str, auth: Auth, db: Db) -> Response:
    auth.require("manage_catalog")
    relationship = _get_relationship(db, auth, relationship_id)
    if relationship.approval_status == "approved":
        raise HTTPException(
            status_code=409,
            detail={
                "code": "RELATIONSHIP_APPROVED",
                "message": "Reject an approved join before deleting it, so past answers stay explainable.",
            },
        )
    audit.record(db, auth, "relationship.deleted", "relationship", relationship.id)
    db.delete(relationship)
    db.commit()
    return Response(status_code=204)


@router.patch("/relationships/{relationship_id}/status", response_model=RelationshipOut)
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
