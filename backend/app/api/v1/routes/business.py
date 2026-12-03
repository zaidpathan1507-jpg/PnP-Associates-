from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy import select

from app.core.security import Administrator, DB
from app.db.models import Account, ActivityLog

router = APIRouter(tags=["Business"])
Offset = Annotated[int, Query(ge=0)]
Limit = Annotated[int, Query(ge=1, le=100)]


class ActivityView(BaseModel):
    id: UUID
    actor: str | None
    action: str
    entity_type: str
    entity_id: UUID
    occurred_at: datetime
    previous_status: str | None
    new_status: str | None


@router.get("/activity", response_model=list[ActivityView])
def activity(_: Administrator, db: DB, offset: Offset = 0, limit: Limit = 50):
    query = select(ActivityLog.id, Account.full_name.label("actor"), ActivityLog.action, ActivityLog.entity_type,
                   ActivityLog.entity_id, ActivityLog.occurred_at,
                   ActivityLog.details["previous_status"].astext.label("previous_status"),
                   ActivityLog.details["new_status"].astext.label("new_status")
                   ).outerjoin(Account, Account.id == ActivityLog.actor_user_id)
    return list(db.execute(query.order_by(ActivityLog.occurred_at.desc(), ActivityLog.id).offset(offset).limit(limit)).mappings())
