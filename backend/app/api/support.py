from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import active_user
from app.db.models import User
from app.db.session import get_db
from app.services import support

router = APIRouter()


class SupportIn(BaseModel):
    text: str = Field(min_length=1, max_length=support.MAX_LEN)


@router.get('/support')
async def my_chat(before: int | None = None, limit: int = 50, u: User = Depends(active_user), db: AsyncSession = Depends(get_db)):
    rows, more = await support.history(db, u.id, before, max(1, min(limit, 100)))
    out = {'items': [support.msg_dict(m) for m in rows], 'has_more': more}  # before the commit expires them
    if not before:
        await support.mark_read(db, u.id, admin_side=False)
    return out


@router.post('/support')
async def write(body: SupportIn, u: User = Depends(active_user), db: AsyncSession = Depends(get_db)):
    return support.msg_dict(await support.from_user(db, u, body.text))
