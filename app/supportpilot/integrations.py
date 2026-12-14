"""Enterprise Jira Cloud (REST API v3) and SMTP Email Automation integrations."""
from __future__ import annotations

import html
import os
import smtplib
from email.message import EmailMessage
from typing import Any

import requests

from .db import (
    get_analytics,
    get_jira_by_issue_key,
    get_jira_by_ticket_id,
    get_ticket,
    list_email_logs,
    list_jira_tickets,
    log_activity,
    log_email,
    save_jira_ticket,
    update_jira_status,
    update_workflow_status,
)


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def is_jira_configured() -> bool:
    return all(
        (
            os.getenv("SUPPORTPILOT_JIRA_BASE_URL", "").strip(),
            os.getenv("SUPPORTPILOT_JIRA_EMAIL", "").strip(),
            os.getenv("SUPPORTPILOT_JIRA_API_TOKEN", "").strip(),
            os.getenv("SUPPORTPILOT_JIRA_PROJECT_KEY", "").strip(),
        )
    )


def is_smtp_configured() -> bool:
    host = os.getenv("SUPPORTPILOT_SMTP_HOST", "").strip()
    username = os.getenv("SUPPORTPILOT_SMTP_USERNAME", "").strip()
    password = os.getenv("SUPPORTPILOT_SMTP_PASSWORD", "").strip()
    sender = os.getenv("SUPPORTPILOT_SMTP_FROM", username).strip()
    return all((host, username, password, sender))


def get_integrations_status() -> dict[str, Any]:
    analytics = get_analytics()
    return {
        "jira": {
            "configured": is_jira_configured(),
            "base_url": os.getenv("SUPPORTPILOT_JIRA_BASE_URL", "").rstrip("/"),
            "project_key": os.getenv("SUPPORTPILOT_JIRA_PROJECT_KEY", ""),
            "issue_type": os.getenv("SUPPORTPILOT_JIRA_ISSUE_TYPE", "Task"),
            "auto_escalate": _env_bool("SUPPORTPILOT_AUTO_ESCALATE_JIRA", False),
            "synced_tickets": analytics["jira_synced_count"],
            "last_sync": analytics["last_jira_sync"],
        },
        "smtp": {
            "configured": is_smtp_configured(),
            "host": os.getenv("SUPPORTPILOT_SMTP_HOST", ""),
            "port": int(os.getenv("SUPPORTPILOT_SMTP_PORT", "587")),
            "from_address": os.getenv("SUPPORTPILOT_SMTP_FROM") or os.getenv("SUPPORTPILOT_SMTP_USERNAME", ""),
            "auto_email": _env_bool("SUPPORTPILOT_AUTO_EMAIL", False),
            "emails_sent_today": analytics["emails_sent_today"],
            "emails_sent_total": analytics["emails_sent_total"],
        },
        "recent_jira_tickets": list_jira_tickets(limit=10),
        "recent_emails": list_email_logs(limit=10),
    }


def _to_adf(text: str) -> dict[str, Any]:
    """Convert plain text into Atlassian Document Format (ADF) for Jira REST API v3."""
    paragraphs = [
        {"type": "paragraph", "content": [{"type": "text", "text": line[:30000]}]}
        for line in text.splitlines()
        if line.strip()
    ]
    if not paragraphs:
        paragraphs = [{"type": "paragraph", "content": [{"type": "text", "text": "No details provided."}]}]
    return {"type": "doc", "version": 1, "content": paragraphs}


def _map_jira_status_to_workflow(jira_status: str) -> str:
    lowered = (jira_status or "").strip().lower()
    if any(k in lowered for k in ("done", "resolved", "closed", "complete")):
        return "Resolved"
    if any(k in lowered for k in ("progress", "review", "investigat", "assigned")):
        return "In Progress"
    return "Open"


def create_jira_issue(ticket_id: str, *, force: bool = False, performed_by: str = "SupportPilot") -> dict[str, Any]:
    base_url = os.getenv("SUPPORTPILOT_JIRA_BASE_URL", "").rstrip("/")
    email = os.getenv("SUPPORTPILOT_JIRA_EMAIL", "")
    token = os.getenv("SUPPORTPILOT_JIRA_API_TOKEN", "")
    project_key = os.getenv("SUPPORTPILOT_JIRA_PROJECT_KEY", "")
    if not all((base_url, email, token, project_key)):
        raise RuntimeError(
            "Jira is not configured. Set SUPPORTPILOT_JIRA_BASE_URL, SUPPORTPILOT_JIRA_EMAIL, "
            "SUPPORTPILOT_JIRA_API_TOKEN, and SUPPORTPILOT_JIRA_PROJECT_KEY in .env."
        )

    ticket = get_ticket(ticket_id)
    if ticket is None:
        raise LookupError(f"Ticket not found: {ticket_id}")

    existing = get_jira_by_ticket_id(ticket_id)
    if existing and not force:
        return {
            "key": existing["jira_issue_key"],
            "id": existing.get("jira_issue_id"),
            "url": existing.get("jira_url"),
            "status": existing.get("jira_status", "To Do"),
            "created": False,
            "already_exists": True,
        }

    escalation_info = ticket.get("escalation") or {}
    assigned_team = escalation_info.get("assigned_team") or ticket.get("queue") or "IT Support"
    escalation_reason = escalation_info.get("escalation_reason") or ("Escalated" if ticket.get("escalated") else "Standard")

    description_text = (
        f"SupportPilot Ticket ID: {ticket_id}\n"
        f"Requester: {ticket.get('requester_name') or 'N/A'} ({ticket.get('requester_email') or 'N/A'})\n"
        f"Predicted Queue / Team: {assigned_team}\n"
        f"Predicted Priority: {ticket.get('priority') or 'Medium'} | Business Impact: {ticket.get('business_impact', 'medium')}\n"
        f"Workflow Status: {ticket.get('workflow_status', 'Open')}\n"
        f"Escalation Reason: {escalation_reason}\n"
        f"AI Confidence Score: {round(float(ticket.get('confidence_score') or 0.0) * 100, 1)}%\n\n"
        f"Original Ticket Body:\n{ticket.get('body', '')}\n\n"
        f"AI Resolution Draft (requires human review):\n"
        f"{ticket.get('response_draft') or 'No response draft available.'}"
    )

    priority_label = (ticket.get("priority") or "unknown").lower().replace(" ", "-")
    payload = {
        "fields": {
            "project": {"key": project_key},
            "summary": f"[SupportPilot] {ticket.get('subject', 'Support ticket')}"[:250],
            "description": _to_adf(description_text),
            "issuetype": {"name": os.getenv("SUPPORTPILOT_JIRA_ISSUE_TYPE", "Task")},
            "labels": ["supportpilot", f"priority-{priority_label}"],
        }
    }

    response = requests.post(
        f"{base_url}/rest/api/3/issue",
        json=payload,
        auth=(email, token),
        headers={"Accept": "application/json", "Content-Type": "application/json"},
        timeout=20,
    )
    if not response.ok:
        raise RuntimeError(f"Jira returned HTTP {response.status_code}: {response.text[:500]}")

    data = response.json()
    issue_key = data.get("key")
    issue_id = data.get("id")
    issue_url = f"{base_url}/browse/{issue_key}"

    saved = save_jira_ticket(
        ticket_id=ticket_id,
        jira_issue_key=issue_key,
        jira_issue_id=str(issue_id) if issue_id else None,
        jira_status="To Do",
        jira_url=issue_url,
        assignee=assigned_team,
        priority=ticket.get("priority") or "Medium",
    )
    log_activity(
        ticket_id=ticket_id,
        action=f"Created Jira issue {issue_key}",
        performed_by=performed_by,
        details={"jira_issue_key": issue_key, "jira_url": issue_url},
    )
    return {
        "key": issue_key,
        "id": issue_id,
        "url": issue_url,
        "status": saved["jira_status"],
        "assignee": saved.get("assignee"),
        "created": True,
        "already_exists": False,
    }


def sync_jira_status(ticket_id: str, *, performed_by: str = "SupportPilot") -> dict[str, Any]:
    base_url = os.getenv("SUPPORTPILOT_JIRA_BASE_URL", "").rstrip("/")
    email = os.getenv("SUPPORTPILOT_JIRA_EMAIL", "")
    token = os.getenv("SUPPORTPILOT_JIRA_API_TOKEN", "")
    if not all((base_url, email, token)):
        raise RuntimeError("Jira is not configured in .env.")

    linked = get_jira_by_ticket_id(ticket_id)
    if linked is None:
        raise LookupError(f"No Jira issue is linked to ticket {ticket_id}")

    issue_key = linked["jira_issue_key"]
    response = requests.get(
        f"{base_url}/rest/api/3/issue/{issue_key}",
        params={"fields": "status,assignee,priority"},
        auth=(email, token),
        headers={"Accept": "application/json"},
        timeout=20,
    )
    if not response.ok:
        raise RuntimeError(f"Jira sync returned HTTP {response.status_code}: {response.text[:500]}")

    fields = response.json().get("fields", {})
    jira_status = fields.get("status", {}).get("name") or linked["jira_status"]
    assignee = (fields.get("assignee") or {}).get("displayName") or linked.get("assignee")

    updated = update_jira_status(issue_key, jira_status, assignee=assignee)
    mapped_workflow = _map_jira_status_to_workflow(jira_status)
    update_workflow_status(ticket_id, mapped_workflow)
    log_activity(
        ticket_id=ticket_id,
        action=f"Synced Jira {issue_key} status: {jira_status} (workflow -> {mapped_workflow})",
        performed_by=performed_by,
        details={"jira_issue_key": issue_key, "jira_status": jira_status, "workflow_status": mapped_workflow},
    )
    return {
        "ticket_id": ticket_id,
        "jira_issue_key": issue_key,
        "jira_status": jira_status,
        "workflow_status": mapped_workflow,
        "assignee": assignee,
        "jira_url": updated.get("jira_url") if updated else linked.get("jira_url"),
        "synced": True,
    }


def add_jira_comment(ticket_id: str, comment_text: str, *, performed_by: str = "SupportPilot") -> dict[str, Any]:
    base_url = os.getenv("SUPPORTPILOT_JIRA_BASE_URL", "").rstrip("/")
    email = os.getenv("SUPPORTPILOT_JIRA_EMAIL", "")
    token = os.getenv("SUPPORTPILOT_JIRA_API_TOKEN", "")
    if not all((base_url, email, token)):
        raise RuntimeError("Jira is not configured in .env.")

    linked = get_jira_by_ticket_id(ticket_id)
    if linked is None:
        raise LookupError(f"No Jira issue is linked to ticket {ticket_id}")

    issue_key = linked["jira_issue_key"]
    response = requests.post(
        f"{base_url}/rest/api/3/issue/{issue_key}/comment",
        json={"body": _to_adf(comment_text)},
        auth=(email, token),
        headers={"Accept": "application/json", "Content-Type": "application/json"},
        timeout=20,
    )
    if not response.ok:
        raise RuntimeError(f"Jira comment failed with HTTP {response.status_code}: {response.text[:500]}")

    log_activity(
        ticket_id=ticket_id,
        action=f"Added comment to Jira {issue_key}",
        performed_by=performed_by,
        details={"jira_issue_key": issue_key},
    )
    return {"ticket_id": ticket_id, "jira_issue_key": issue_key, "commented": True}


def handle_jira_webhook(payload: dict[str, Any], secret: str | None = None) -> dict[str, Any]:
    expected_secret = os.getenv("SUPPORTPILOT_JIRA_WEBHOOK_SECRET", "").strip()
    if expected_secret and secret != expected_secret:
        raise PermissionError("Invalid Jira webhook secret.")

    issue = payload.get("issue") or {}
    issue_key = issue.get("key")
    fields = issue.get("fields") or {}
    new_status = (fields.get("status") or {}).get("name")
    assignee = (fields.get("assignee") or {}).get("displayName")

    if not issue_key or not new_status:
        return {"ignored": True, "reason": "Missing issue key or status"}

    linked = get_jira_by_issue_key(issue_key)
    if not linked:
        return {"ignored": True, "reason": f"Unlinked Jira issue {issue_key}"}

    ticket_id = linked["ticket_id"]
    update_jira_status(issue_key, new_status, assignee=assignee)
    mapped_workflow = _map_jira_status_to_workflow(new_status)
    update_workflow_status(ticket_id, mapped_workflow)
    log_activity(
        ticket_id=ticket_id,
        action=f"Jira webhook updated {issue_key} to '{new_status}' (SupportPilot -> {mapped_workflow})",
        performed_by="Jira Webhook",
        details={"jira_issue_key": issue_key, "jira_status": new_status, "workflow_status": mapped_workflow},
    )

    email_sent = False
    if _env_bool("SUPPORTPILOT_AUTO_EMAIL", False) and is_smtp_configured():
        ticket = get_ticket(ticket_id)
        if ticket and ticket.get("requester_email"):
            try:
                send_ticket_email(ticket_id, ticket["requester_email"], event_type="status_update")
                email_sent = True
            except Exception:
                email_sent = False

    return {
        "synced": True,
        "ticket_id": ticket_id,
        "jira_issue_key": issue_key,
        "jira_status": new_status,
        "workflow_status": mapped_workflow,
        "email_notified": email_sent,
    }


def _build_email_content(
    ticket: dict[str, Any],
    event_type: str,
    custom_message: str | None = None,
) -> tuple[str, str, str]:
    ticket_id = ticket["ticket_id"]
    subject_text = ticket.get("subject") or "Support Request"
    status = ticket.get("workflow_status") or "Open"
    priority = ticket.get("priority") or "Medium"
    queue = ticket.get("queue") or "IT Support"
    jira = ticket.get("jira_ticket") or {}
    jira_key = jira.get("jira_issue_key")
    jira_url = jira.get("jira_url")
    draft = custom_message or ticket.get("response_draft") or "Our support team is reviewing your request."

    if event_type == "ticket_received":
        email_subject = f"[SupportPilot #{ticket_id}] Ticket Received: {subject_text}"
        headline = "We have received your IT support request"
        intro = (
            f"Your ticket {ticket_id} has been logged and classified under {queue} "
            f"(Priority: {priority})."
        )
    elif event_type == "escalated":
        email_subject = f"[SupportPilot #{ticket_id}] Escalated to {queue}: {subject_text}"
        headline = "Your ticket has been escalated to a specialist team"
        intro = (
            f"Our AI system flagged ticket {ticket_id} for human engineering review "
            f"and routed it to {queue}."
        )
    elif event_type == "status_update":
        email_subject = f"[SupportPilot #{ticket_id}] Status Updated to {status}: {subject_text}"
        headline = f"Ticket status updated: {status}"
        intro = f"The status of your support ticket {ticket_id} is now {status}."
    else:
        email_subject = f"[SupportPilot #{ticket_id}] Resolution Update: {subject_text}"
        headline = "Troubleshooting guidance for your support ticket"
        intro = f"Here is the latest update and troubleshooting guidance for ticket {ticket_id}."

    jira_line_plain = f"\nJira Reference: {jira_key} ({jira_url})" if jira_key else ""
    plain_body = (
        f"{headline}\n\n"
        f"{intro}\n"
        f"Ticket ID: {ticket_id}\n"
        f"Status: {status} | Priority: {priority} | Team: {queue}{jira_line_plain}\n\n"
        f"Details / Troubleshooting Steps:\n{draft}\n\n"
        f"— SupportPilot AI Ticket Resolution Agent"
    )

    jira_badge_html = ""
    if jira_key:
        safe_url = html.escape(jira_url or "#")
        jira_badge_html = (
            f"<p style='margin:8px 0 0'><strong>Jira Issue:</strong> "
            f"<a href='{safe_url}' style='color:#2563eb'>{html.escape(jira_key)}</a></p>"
        )

    html_body = f"""\
<!DOCTYPE html>
<html>
<body style="font-family:Arial,Helvetica,sans-serif;background:#f8fafc;padding:24px;color:#0f172a;">
  <div style="max-width:600px;margin:0 auto;background:#ffffff;border:1px solid #e2e8f0;border-radius:10px;padding:24px;">
    <div style="font-size:12px;font-weight:700;letter-spacing:0.06em;color:#2563eb;text-transform:uppercase;">SupportPilot · AI Ticket Resolution</div>
    <h2 style="margin:8px 0 12px;font-size:20px;color:#0f172a;">{html.escape(headline)}</h2>
    <p style="margin:0 0 16px;line-height:1.5;color:#334155;">{html.escape(intro)}</p>
    <div style="background:#f1f5f9;border-radius:8px;padding:12px 16px;margin-bottom:16px;font-size:14px;">
      <p style="margin:0;"><strong>Ticket ID:</strong> {html.escape(ticket_id)}</p>
      <p style="margin:6px 0 0;"><strong>Status:</strong> {html.escape(status)} &nbsp;|&nbsp; <strong>Priority:</strong> {html.escape(priority)} &nbsp;|&nbsp; <strong>Team:</strong> {html.escape(queue)}</p>
      {jira_badge_html}
    </div>
    <div style="border-left:3px solid #2563eb;padding-left:14px;margin:16px 0;white-space:pre-line;line-height:1.6;color:#1e293b;">
      {html.escape(draft)}
    </div>
    <p style="margin-top:20px;font-size:12px;color:#64748b;">Sent by SupportPilot Email Automation. Please reply to your IT service desk if you need further help.</p>
  </div>
</body>
</html>"""
    return email_subject, plain_body, html_body


def send_ticket_email(
    ticket_id: str,
    recipient: str | None = None,
    *,
    event_type: str = "resolution_draft",
    custom_message: str | None = None,
    performed_by: str = "SupportPilot",
) -> dict[str, Any]:
    host = os.getenv("SUPPORTPILOT_SMTP_HOST", "").strip()
    username = os.getenv("SUPPORTPILOT_SMTP_USERNAME", "").strip()
    password = os.getenv("SUPPORTPILOT_SMTP_PASSWORD", "").strip()
    sender = (os.getenv("SUPPORTPILOT_SMTP_FROM", "") or username).strip()
    if not all((host, username, password, sender)):
        raise RuntimeError(
            "SMTP is not configured. Set SUPPORTPILOT_SMTP_HOST, SUPPORTPILOT_SMTP_USERNAME, "
            "SUPPORTPILOT_SMTP_PASSWORD, and SUPPORTPILOT_SMTP_FROM in .env."
        )

    ticket = get_ticket(ticket_id)
    if ticket is None:
        raise LookupError(f"Ticket not found: {ticket_id}")

    target_recipient = (recipient or ticket.get("requester_email") or "").strip()
    if not target_recipient:
        raise ValueError("No recipient email provided and ticket has no requester_email.")

    email_subject, plain_body, html_body = _build_email_content(ticket, event_type, custom_message)

    message = EmailMessage()
    message["Subject"] = email_subject
    message["From"] = sender
    message["To"] = target_recipient
    message.set_content(plain_body)
    message.add_alternative(html_body, subtype="html")

    port = int(os.getenv("SUPPORTPILOT_SMTP_PORT", "587"))
    try:
        if port == 465:
            with smtplib.SMTP_SSL(host, port, timeout=20) as server:
                server.login(username, password)
                server.send_message(message)
        else:
            with smtplib.SMTP(host, port, timeout=20) as server:
                server.starttls()
                server.login(username, password)
                server.send_message(message)
    except Exception as exc:
        log_email(ticket_id, target_recipient, email_subject, event_type, "failed", str(exc))
        raise

    log_email(ticket_id, target_recipient, email_subject, event_type, "sent")
    log_activity(
        ticket_id=ticket_id,
        action=f"Sent {event_type} email to {target_recipient}",
        performed_by=performed_by,
        details={"recipient": target_recipient, "event_type": event_type, "subject": email_subject},
    )
    return {
        "sent": True,
        "recipient": target_recipient,
        "ticket_id": ticket_id,
        "event_type": event_type,
        "subject": email_subject,
    }
