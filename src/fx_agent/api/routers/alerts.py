from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from ...alerts.base import Alert, AlertTier
from ...alerts.dispatcher import AlertDispatcher

router = APIRouter(prefix="/alerts", tags=["alerts"])


class TestAlertPayload(BaseModel):
    tier: AlertTier
    title: str = "fx-agent test alert"
    body: str = "this is a test"


@router.post("/test")
async def send_test_alert(payload: TestAlertPayload) -> dict[str, str]:
    dispatcher = AlertDispatcher()
    await dispatcher.send(
        Alert(tier=payload.tier, title=payload.title, body=payload.body)
    )
    return {"status": "dispatched"}
