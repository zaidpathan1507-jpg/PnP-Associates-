from sqlalchemy import select
from sqlalchemy.orm import aliased

from app.db.models import Screenshot, Surveillance, SurveillanceScreenshot


def screenshot_links():
    """Resolve shared links and original single-record attachments within the same owner."""
    anchor = aliased(Surveillance)
    shared = (
        select(SurveillanceScreenshot.record_id, SurveillanceScreenshot.screenshot_id)
        .join(Screenshot, Screenshot.id == SurveillanceScreenshot.screenshot_id)
        .join(anchor, anchor.id == Screenshot.surveillance_id)
        .join(Surveillance, Surveillance.id == SurveillanceScreenshot.record_id)
        .where(anchor.assessor_id == Surveillance.assessor_id)
    )
    direct = select(Screenshot.surveillance_id.label("record_id"), Screenshot.id.label("screenshot_id"))
    return direct.union(shared).subquery()
