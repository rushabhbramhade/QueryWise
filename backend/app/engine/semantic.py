from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import DataObject, DataSource, MetricDefinition, Relationship


@dataclass(frozen=True)
class Catalog:
    """Approved semantic context for one tenant + source. Only approved metrics are usable."""

    source: DataSource
    metrics: dict[str, MetricDefinition]
    objects: dict[str, DataObject]
    relationships: list[Relationship] = field(default_factory=list)

    def metric(self, key: str) -> MetricDefinition | None:
        return self.metrics.get(key)

    def dimension(self, metric: MetricDefinition, key: str) -> dict | None:
        return (metric.dimensions or {}).get(key)

    def metric_terms(self) -> list[tuple[str, MetricDefinition]]:
        terms: list[tuple[str, MetricDefinition]] = []
        for metric in self.metrics.values():
            for phrase in [metric.business_name, *metric.synonyms]:
                terms.append((phrase.lower(), metric))
        return terms


def load_catalog(db: Session, tenant_id: str, source: DataSource) -> Catalog:
    metrics = (
        db.execute(
            select(MetricDefinition).where(
                MetricDefinition.tenant_id == tenant_id,
                MetricDefinition.source_id == source.id,
                MetricDefinition.status == "approved",
            )
        )
        .scalars()
        .all()
    )
    objects = (
        db.execute(
            select(DataObject).where(
                DataObject.tenant_id == tenant_id,
                DataObject.source_id == source.id,
                DataObject.is_allowed.is_(True),
            )
        )
        .scalars()
        .all()
    )
    relationships = (
        db.execute(
            select(Relationship).where(
                Relationship.tenant_id == tenant_id,
                Relationship.source_id == source.id,
                Relationship.approval_status == "approved",
            )
        )
        .scalars()
        .all()
    )
    return Catalog(
        source=source,
        metrics={metric.key: metric for metric in metrics},
        objects={obj.name.lower(): obj for obj in objects},
        relationships=list(relationships),
    )


def semantic_version(db: Session, tenant_id: str, source_id: str) -> int:
    versions = (
        db.execute(
            select(MetricDefinition.version).where(
                MetricDefinition.tenant_id == tenant_id,
                MetricDefinition.source_id == source_id,
            )
        )
        .scalars()
        .all()
    )
    return max(versions, default=1)
