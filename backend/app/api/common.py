from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import Header

from app.db.models import SearchJob
from app.errors import AppError
from app.services import validation


def now() -> datetime:
    return datetime.now(UTC)


def idem_key(idempotency_key: str | None = Header(default=None, alias='Idempotency-Key')) -> str:
    """Charged endpoints accept an Idempotency-Key so a retried request never charges twice."""
    if idempotency_key is None:
        return uuid.uuid4().hex
    k = idempotency_key.strip()
    if not (8 <= len(k) <= 64) or not all(c.isalnum() or c in '-_' for c in k):
        raise AppError('VALIDATION', 'Bad Idempotency-Key', status=422)
    return k


def parse_username(raw: str, min_len: int = validation.COLLECTIBLE_MIN) -> str:
    u = validation.normalize(raw)
    if validation.issue(u, min_len):
        raise AppError('INVALID_USERNAME', f'Invalid username: {validation.issue(u, min_len)}', status=400)
    return u


def page_params(limit: int, cursor: str | None) -> tuple[int, int]:
    limit = max(1, min(limit, 200))
    try:
        offset = int(cursor) if cursor else 0
    except ValueError:
        offset = 0
    return limit, max(0, offset)


def page(items: list, limit: int, offset: int, has_more: bool) -> dict:
    return {'items': items, 'next_cursor': str(offset + limit) if has_more else None}


def job_dict(j: SearchJob, results: list | None = None, recent: list | None = None, preview: list[str] | None = None) -> dict:
    wu = j.waiting_until if j.waiting_until and j.waiting_until > now() else None
    return {
        'id': str(j.id),
        'mode': j.mode,
        'filters': j.filters,
        'pattern': j.pattern,
        'status': j.status.value,
        'checked': j.checked,
        'found': j.found,
        'target': j.target,
        'max_checks': j.max_checks,
        'error': j.error,
        'waiting_until': wu,
        'waiting_reason': j.waiting_reason if wu else None,
        'created_at': j.created_at,
        'finished_at': j.finished_at,
        'results': results if results is not None else [],
        'recent': recent or [],
        'preview': preview or [],
    }
