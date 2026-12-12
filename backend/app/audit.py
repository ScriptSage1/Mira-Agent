from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from .models import AuditLog


def audit(db: Session, *, user_id: str | None, action: str, entity_type: str, entity_id: str,
          exam_id: str | None = None, **details: Any) -> None:
    """Record an action. Callers must not put student answer text in ``details``."""
    db.add(AuditLog(user_id=user_id, action=action, entity_type=entity_type, entity_id=entity_id,
                    exam_id=exam_id, details=details))
