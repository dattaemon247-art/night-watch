from typing import Any
from pydantic import BaseModel, ConfigDict


class EventEnvelope(BaseModel):
    model_config = ConfigDict(extra="allow")

    session_id: str
    seq: int
    type: str
    ts: str
    received_at: str
