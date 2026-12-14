"""FastAPI entry point and static frontend for SupportPilot."""
from __future__ import annotations

import json
import os
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from fastapi import BackgroundTasks, FastAPI, Header, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse
from fastapi.staticfiles import StaticFiles

from .supportpilot.config import ARTIFACTS_DIR
from .supportpilot.db import (
    get_activity_logs,
    get_analytics,
    get_ticket,
    init_db,
    list_email_logs,
    list_escalations,
    list_tickets,
    log_activity,
    save_escalation,
    save_ticket,
    save_ticket_response,
    export_tickets_csv,
    list_feedback,
    save_feedback,
    update_escalation_status,
    update_workflow_status,
)
from .supportpilot.integrations import (
    add_jira_comment,
    create_jira_issue,
    get_integrations_status,
    handle_jira_webhook,
    is_jira_configured,
    is_smtp_configured,
    send_ticket_email,
    sync_jira_status,
)
from .supportpilot.pipeline import TicketPipeline
from .supportpilot.schemas import (
    EmailTicketRequest,
    IntegrationTicketRequest,
    JiraCommentRequest,
    KnowledgeSearchRequest,
    TicketRequest,
    EscalationStatusRequest,
    TicketFeedbackRequest,
    TicketStatusRequest,
)
from .supportpilot.user_portal import create_user_portal_router, record_status_event

pipeline = TicketPipeline()
_APP_STARTED_AT = datetime.now(timezone.utc)
PROJECT_ROOT = Path(__file__).resolve().parents[1]
FRONTEND_DIR = PROJECT_ROOT / "frontend"
METRICS_FILE = PROJECT_ROOT / "training" / "model_metrics.json"


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(
    title="SupportPilot API",
    description="AI Ticket Resolution Agent with Multi-Agent Workflows, RAG, Jira Cloud, and SMTP Email Automation.",
    version="1.0.0",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:8501",
        "http://127.0.0.1:8501",
        "http://localhost:8000",
        "http://127.0.0.1:8000",
    ],
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH"],
    allow_headers=["*"],
)

# Authenticated customer portal routes: registration, login, ticket history and tracking.
app.include_router(create_user_portal_router(pipeline))


def _new_ticket_id() -> str:
    return f"SP-{datetime.now(timezone.utc):%Y%m%d}-{uuid4().hex[:6].upper()}"


def _ticket_record(ticket_id: str, ticket: TicketRequest, result: dict, *, response: bool = False) -> dict:
    predictions = result["predictions"]
    return {
        "ticket_id": ticket_id,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "subject": ticket.subject,
        "body": ticket.body,
        "language": ticket.language,
        "queue": predictions.get("queue", {}).get("label") or result.get("assigned_team"),
        "priority": predictions.get("priority", {}).get("label") or ticket.business_impact.title(),
        "type": predictions.get("type", {}).get("label"),
        "tags": result.get("tags", []),
        "status": result.get(
            "status",
            "classified" if any(x.get("available") for x in predictions.values()) else "models_not_trained",
        ),
        "workflow_status": "Open",
        "escalated": result.get("escalated", False),
        "response_draft": result.get("response_draft") if response else None,
        "sources": result.get("sources", []) if response else [],
        "predictions": predictions,
        "model_status": json.dumps(result.get("model_health", {}), ensure_ascii=False),
        "requester_name": ticket.requester_name,
        "requester_email": ticket.requester_email,
        "business_impact": ticket.business_impact,
        "contact_method": ticket.contact_method,
        "confidence_score": result.get("confidence_score", 0.0),
        "agent_trace": result.get("agent_trace", []),
        "processing_time_ms": result.get("processing_time_ms", 0.0),
    }


def _run_post_resolve_automations(
    ticket_id: str,
    escalated: bool,
    requester_email: str | None,
) -> None:
    """Non-blocking Jira & SMTP background workflow (keeps API response <5s)."""
    if escalated and _env_bool("SUPPORTPILOT_AUTO_ESCALATE_JIRA", False) and is_jira_configured():
        try:
            create_jira_issue(ticket_id, performed_by="Escalation Agent")
        except Exception as exc:
            log_activity(ticket_id, f"Auto-Jira creation failed: {exc}", "Escalation Agent")

    if requester_email and _env_bool("SUPPORTPILOT_AUTO_EMAIL", False) and is_smtp_configured():
        event_type = "escalated" if escalated else "resolution_draft"
        try:
            send_ticket_email(ticket_id, requester_email, event_type=event_type, performed_by="Email Automation")
        except Exception as exc:
            log_activity(ticket_id, f"Auto-email failed: {exc}", "Email Automation")


def _run_status_update_email(ticket_id: str, requester_email: str | None) -> None:
    if requester_email and _env_bool("SUPPORTPILOT_AUTO_EMAIL", False) and is_smtp_configured():
        try:
            send_ticket_email(ticket_id, requester_email, event_type="status_update", performed_by="Email Automation")
        except Exception as exc:
            log_activity(ticket_id, f"Status update email failed: {exc}", "Email Automation")


@app.get("/health")
def health():
    uptime_sec = round((datetime.now(timezone.utc) - _APP_STARTED_AT).total_seconds(), 1)
    return {
        "status": "ok",
        "uptime_seconds": uptime_sec,
        "services": {
            **pipeline.health(),
            "jira_configured": is_jira_configured(),
            "smtp_configured": is_smtp_configured(),
        },
    }


@app.post("/tickets/predict")
def predict_ticket(ticket: TicketRequest):
    ticket_id = ticket.ticket_id or _new_ticket_id()
    result = pipeline.predict(ticket.subject, ticket.body)
    save_ticket(_ticket_record(ticket_id, ticket, result))
    log_activity(ticket_id, "Ticket classified", "Diagnosis Agent", {"escalated": result.get("escalated")})
    return {"ticket_id": ticket_id, **result}


@app.post("/tickets/resolve")
def resolve_ticket(ticket: TicketRequest, background_tasks: BackgroundTasks):
    ticket_id = ticket.ticket_id or _new_ticket_id()
    result = pipeline.resolve(
        ticket.subject,
        ticket.body,
        ticket.language,
        business_impact=ticket.business_impact,
    )
    save_ticket(_ticket_record(ticket_id, ticket, result, response=True))

    # Persist response history (PDF Section 9: Ticket_Responses)
    if result.get("response_draft"):
        save_ticket_response(
            ticket_id=ticket_id,
            generated_response=result["response_draft"],
            confidence_score=float(result.get("confidence_score") or 0.0),
            agent_trace=result.get("agent_trace") or [],
        )

    # Persist escalation record when flagged (PDF Section 9: Escalations)
    if result.get("escalated"):
        save_escalation(
            ticket_id=ticket_id,
            assigned_team=result.get("assigned_team") or "IT Support Desk",
            escalation_reason=", ".join(result.get("escalation_reasons") or ["manual_review_required"]),
            status="Open",
        )

    log_activity(
        ticket_id,
        "Multi-agent resolution completed",
        "Multi-Agent Orchestrator",
        {
            "escalated": result.get("escalated"),
            "confidence_score": result.get("confidence_score"),
            "assigned_team": result.get("assigned_team"),
        },
    )

    background_tasks.add_task(
        _run_post_resolve_automations,
        ticket_id,
        bool(result.get("escalated")),
        ticket.requester_email,
    )
    return {"ticket_id": ticket_id, **result}


@app.get("/tickets")
def tickets(limit: int = Query(default=250, ge=1, le=1000)):
    return {"tickets": list_tickets(limit)}


@app.get("/tickets/{ticket_id}")
def get_ticket_by_id(ticket_id: str):
    record = get_ticket(ticket_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Ticket not found")
    return record


@app.patch("/tickets/{ticket_id}/status")
def set_ticket_status(ticket_id: str, request: TicketStatusRequest, background_tasks: BackgroundTasks):
    previous = get_ticket(ticket_id)
    if not update_workflow_status(ticket_id, request.status):
        raise HTTPException(status_code=404, detail="Ticket not found")
    previous_status = str((previous or {}).get("workflow_status") or "Open")
    record_status_event(ticket_id, previous_status, request.status)
    log_activity(
        ticket_id,
        f"Status changed from {previous_status} to {request.status}",
        "Support Engineer",
        {"previous_status": previous_status, "new_status": request.status},
    )
    if previous and previous.get("requester_email"):
        background_tasks.add_task(_run_status_update_email, ticket_id, previous.get("requester_email"))
    return {"ticket_id": ticket_id, "workflow_status": request.status}


@app.get("/tickets/{ticket_id}/activity")
def ticket_activity(ticket_id: str, limit: int = Query(default=50, ge=1, le=200)):
    if get_ticket(ticket_id) is None:
        raise HTTPException(status_code=404, detail="Ticket not found")
    return {"ticket_id": ticket_id, "activities": get_activity_logs(ticket_id=ticket_id, limit=limit)}


@app.get("/activity")
def all_activity(limit: int = Query(default=100, ge=1, le=500)):
    return {"activities": get_activity_logs(limit=limit)}


@app.get("/escalations")
def escalations(limit: int = Query(default=100, ge=1, le=500)):
    return {"escalations": list_escalations(limit=limit)}


@app.get("/emails")
def email_logs(ticket_id: str | None = None, limit: int = Query(default=50, ge=1, le=200)):
    return {"emails": list_email_logs(ticket_id=ticket_id, limit=limit)}


@app.get("/knowledge/status")
def knowledge_status():
    """Report whether the RAG knowledge index is ready."""
    return pipeline.retriever.health()


@app.post("/knowledge/search")
def knowledge_search(request: KnowledgeSearchRequest):
    """Retrieve relevant indexed knowledge chunks without generating a draft."""
    status = pipeline.retriever.health()
    if not status.get("ready"):
        raise HTTPException(
            status_code=503,
            detail=status.get("error") or "Knowledge retrieval is not ready.",
        )
    results = pipeline.retriever.search(request.query, top_k=request.top_k)
    return {"query": request.query, "count": len(results), "sources": results}


@app.get("/analytics")
def analytics():
    return get_analytics()


@app.post("/admin/seed-demo")
def seed_demo_endpoint():
    from scripts.seed_demo_data import seed_demo_data
    return seed_demo_data()

@app.get("/analytics/export")
def analytics_export_csv():
    csv_body = export_tickets_csv()
    return PlainTextResponse(
        content=csv_body,
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=supportpilot_analytics_report.csv"},
    )


@app.post("/tickets/{ticket_id}/feedback")
def submit_ticket_feedback(ticket_id: str, request: TicketFeedbackRequest):
    if get_ticket(ticket_id) is None:
        raise HTTPException(status_code=404, detail="Ticket not found")
    record = save_feedback(
        ticket_id=ticket_id,
        rating=request.rating,
        satisfied=request.satisfied,
        comment=request.comment,
    )
    log_activity(
        ticket_id,
        f"User submitted satisfaction rating ({request.rating}/5)",
        "End User",
        {"rating": request.rating, "satisfied": record["satisfied"]},
    )
    return record


@app.get("/feedback")
def feedback_list(ticket_id: str | None = None, limit: int = Query(default=100, ge=1, le=500)):
    return {"feedback": list_feedback(ticket_id=ticket_id, limit=limit)}


@app.patch("/escalations/{escalation_id}")
def patch_escalation_status(escalation_id: int, request: EscalationStatusRequest):
    updated = update_escalation_status(escalation_id, request.status)
    if updated is None:
        raise HTTPException(status_code=404, detail="Escalation not found")
    log_activity(
        updated["ticket_id"],
        f"Escalation #{escalation_id} marked {request.status}",
        "Support Engineer",
        {"escalation_id": escalation_id, "status": request.status},
    )
    if request.status == "Resolved":
        update_workflow_status(updated["ticket_id"], "Resolved")
    return updated


@app.get("/models/performance")
def model_performance():
    if not METRICS_FILE.exists():
        raise HTTPException(status_code=404, detail="Training metrics file was not found")
    report = json.loads(METRICS_FILE.read_text(encoding="utf-8"))
    classifier_targets = pipeline.classifier.health().get("available_models", {})
    annotated = []
    for item in report.get("models", []):
        model = dict(item)
        key = model["key"]
        if key.startswith("textcnn_"):
            artifact_path = ARTIFACTS_DIR / key
            available = (artifact_path / "textcnn.pt").is_file() and (artifact_path / "tokenizer").is_dir()
        else:
            artifact_path = ARTIFACTS_DIR / key
            available = bool(classifier_targets.get(key, False))
        model["artifact_available"] = available
        model["artifact_path"] = str(artifact_path)
        annotated.append(model)
    report["models"] = annotated
    report["artifacts_directory"] = str(ARTIFACTS_DIR)
    report["classifier_device"] = pipeline.classifier.health().get("device", "unknown")
    return report


# ---------------------------------------------------------------------------
# Enterprise Integrations: Jira Cloud & SMTP Email Automation
# ---------------------------------------------------------------------------
@app.get("/integrations/status")
def integrations_status():
    return get_integrations_status()


@app.post("/integrations/jira")
def jira_create(request: IntegrationTicketRequest):
    try:
        return create_jira_issue(request.ticket_id, force=request.force, performed_by="Admin UI")
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Jira request failed: {exc}") from exc


@app.post("/integrations/jira/{ticket_id}/sync")
def jira_sync(ticket_id: str):
    try:
        return sync_jira_status(ticket_id, performed_by="Admin UI")
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Jira sync failed: {exc}") from exc


@app.post("/integrations/jira/{ticket_id}/comment")
def jira_comment(ticket_id: str, request: JiraCommentRequest):
    try:
        return add_jira_comment(ticket_id, request.comment, performed_by="Admin UI")
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Jira comment failed: {exc}") from exc


@app.post("/integrations/jira/webhook")
def jira_webhook(
    payload: dict[str, Any],
    x_supportpilot_webhook_secret: str | None = Header(default=None),
):
    try:
        return handle_jira_webhook(payload, secret=x_supportpilot_webhook_secret)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Webhook processing failed: {exc}") from exc


@app.post("/integrations/email")
def email_send(request: EmailTicketRequest):
    try:
        return send_ticket_email(
            request.ticket_id,
            request.recipient,
            event_type=request.event_type,
            custom_message=request.custom_message,
            performed_by="Admin UI",
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Email delivery failed: {exc}") from exc


# Serve the responsive HTML/CSS/JS application from the same origin as the API.
# This mount must remain after API routes so /docs and /tickets/* reach FastAPI first.
if FRONTEND_DIR.exists():
    app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
