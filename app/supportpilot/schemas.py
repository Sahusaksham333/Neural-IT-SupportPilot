from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class TicketRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    ticket_id: str | None = Field(default=None, min_length=8, max_length=100)
    subject: str = Field(min_length=3, max_length=500)
    body: str = Field(min_length=5, max_length=20000)
    language: str = Field(default="auto", max_length=20)
    requester_name: str | None = Field(default=None, max_length=120)
    requester_email: str | None = Field(default=None, max_length=320)
    business_impact: Literal["low", "medium", "high", "critical"] = "medium"
    contact_method: Literal["Email", "Phone", "Chat"] = "Email"


class KnowledgeSearchRequest(BaseModel):
    """Search the indexed SupportPilot knowledge base."""

    query: str = Field(min_length=3, max_length=5000)
    top_k: int = Field(default=4, ge=1, le=10)


class TicketStatusRequest(BaseModel):
    status: Literal["Open", "In Progress", "Resolved"]


class IntegrationTicketRequest(BaseModel):
    ticket_id: str = Field(min_length=8, max_length=100)
    force: bool = False


class JiraCommentRequest(BaseModel):
    comment: str = Field(min_length=1, max_length=5000)


class EmailTicketRequest(BaseModel):
    ticket_id: str = Field(min_length=8, max_length=100)
    recipient: str | None = Field(default=None, min_length=5, max_length=320)
    event_type: Literal["ticket_received", "resolution_draft", "escalated", "status_update", "manual"] = "resolution_draft"
    custom_message: str | None = Field(default=None, max_length=10000)


class TicketPrediction(BaseModel):
    ticket_id: str
    queue: dict
    type: dict
    priority: dict
    tags: list[dict]
    escalated: bool
    escalation_reasons: list[str]
    model_health: dict


class TicketResolution(TicketPrediction):
    sources: list[dict]
    response_draft: str
    generation_error: str | None = None
    status: str
    confidence_score: float = 0.0
    assigned_team: str | None = None
    agent_trace: list[dict] = Field(default_factory=list)


class TicketFeedbackRequest(BaseModel):
    rating: int = Field(ge=1, le=5)
    satisfied: bool | None = None
    comment: str | None = Field(default=None, max_length=1000)


class EscalationStatusRequest(BaseModel):
    status: Literal["Open", "In Progress", "Resolved"]
