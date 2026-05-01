from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from db.connection import get_cursor

router = APIRouter()

VALID_ACTIONS = {"save", "dismiss", "negative"}


class FeedbackBody(BaseModel):
    alert_id: str
    action: str
    note: str | None = None


@router.post("/feedback")
def post_feedback(body: FeedbackBody):
    if body.action not in VALID_ACTIONS:
        raise HTTPException(
            status_code=400,
            detail=f"action must be one of: {', '.join(sorted(VALID_ACTIONS))}",
        )

    with get_cursor() as cur:
        cur.execute(
            "SELECT 1 FROM signals.alerts WHERE id = %s",
            (body.alert_id,),
        )
        if not cur.fetchone():
            raise HTTPException(status_code=404, detail="Alert not found")

        cur.execute("""
            INSERT INTO feedback.actions (alert_id, action, note)
            VALUES (%s, %s, %s)
        """, (body.alert_id, body.action, body.note))

    return {"status": "ok"}


@router.get("/api/metrics")
def get_metrics():
    with get_cursor() as cur:
        cur.execute("SELECT * FROM feedback.signal_performance")
        cols = [d[0] for d in cur.description]
        rows = [dict(zip(cols, r)) for r in cur.fetchall()]
    return {"signal_performance": rows}
