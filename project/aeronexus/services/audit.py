"""Structured audit logging service."""

from __future__ import annotations

import csv
import io
import json
from typing import Any

from aeronexus.extensions import db
from aeronexus.models import AuditLog


def record_audit(
    actor: str,
    action: str,
    entity_type: str,
    entity_id: str | int,
    details: dict[str, Any] | None = None,
    user_id: int | None = None,
) -> AuditLog:
    """Create and persist an AuditLog entry."""
    entry = AuditLog(
        actor=actor,
        user_id=user_id,
        action=action,
        entity_type=entity_type,
        entity_id=str(entity_id),
        details_json=json.dumps(details or {}, default=str),
    )
    db.session.add(entry)
    return entry


def export_audit_csv(logs: list[AuditLog]) -> str:
    """Serialize AuditLog entries to CSV for operational compliance reports."""
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["id", "created_at", "actor", "action", "entity_type", "entity_id", "details"])
    for log in logs:
        writer.writerow(
            [
                log.id,
                log.created_at.isoformat(),
                log.actor,
                log.action,
                log.entity_type,
                log.entity_id,
                log.details_json,
            ]
        )
    return output.getvalue()
