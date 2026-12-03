from datetime import date, datetime, time, timedelta, timezone

from fastapi import APIRouter, HTTPException

from app.core.security import Administrator, DB
from app.db.dashboard import DASHBOARD

router = APIRouter(tags=["Dashboard"])
INDIA_TZ = timezone(timedelta(hours=5, minutes=30), "IST")


@router.get("/dashboard")
def dashboard(_: Administrator, db: DB, start: date | None = None, end: date | None = None):
    today = datetime.now(INDIA_TZ).date()
    end = end or today
    start = start or (end - timedelta(days=29) if end.toordinal() > 29 else date.min)
    if end < start or (end - start).days >= 366 or end == date.max:
        raise HTTPException(422, "Choose a valid date range of up to 366 days.")

    data = db.execute(DASHBOARD, {
        "start_date": start,
        "end_date": end,
        "today": today,
        "upload_start": datetime.combine(start, time.min, INDIA_TZ),
        "upload_end": datetime.combine(end + timedelta(days=1), time.min, INDIA_TZ),
    }).scalar_one()
    return {**data, "start": start, "end": end, "today": today, "timezone": "Asia/Kolkata"}
