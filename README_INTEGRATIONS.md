# SupportPilot – Jira Cloud, SMTP Email & Multi-Agent Integration Guide

This upgraded codebase implements all four milestones from the **SupportPilot – AI Ticket Resolution Agent** specification, including:
- **Multi-Agent Orchestrator** (`app/supportpilot/agents.py`): Diagnosis Agent -> Knowledge Retrieval Agent -> Resolution Generation Agent -> Escalation Agent (uses LangGraph when installed, with a built-in fallback).
- **Jira Cloud REST API v3 Lifecycle** (`app/supportpilot/integrations.py`): Duplicate-safe issue creation (ADF format), status sync (`GET /rest/api/3/issue/{key}`), comments, and bi-directional webhook sync (`POST /integrations/jira/webhook`).
- **SMTP Email Automation** (`app/supportpilot/integrations.py`): HTML + plain-text email templates for `ticket_received`, `resolution_draft`, `escalated`, and `status_update`, with non-blocking FastAPI `BackgroundTasks` and SQLite delivery logging.
- **Full Database Schema** (`app/supportpilot/db.py`): `tickets`, `ticket_responses`, `jira_tickets`, `escalations`, `activity_logs`, and `email_logs`.
- **Admin UI & Streamlit Dashboard**: Live Jira/SMTP status cards, Multi-Agent workflow trace viewer, one-click Jira Create/Sync and Email Send controls, and Escalations/Activity Logs views.

---

## 1. Quick Setup (`.env`)

Copy `.env.example` to `.env` and fill in your credentials:

```bash
cp .env.example .env
```

### Jira Cloud Settings
1. Go to **Atlassian Account Settings → Security → API tokens** and create an API token.
2. Set in `.env`:
   ```env
   SUPPORTPILOT_JIRA_BASE_URL=https://your-domain.atlassian.net
   SUPPORTPILOT_JIRA_EMAIL=your-email@company.com
   SUPPORTPILOT_JIRA_API_TOKEN=ATATT3xFfGF0...
   SUPPORTPILOT_JIRA_PROJECT_KEY=SUP
   SUPPORTPILOT_JIRA_ISSUE_TYPE=Task
   SUPPORTPILOT_JIRA_WEBHOOK_SECRET=my-optional-secret
   SUPPORTPILOT_AUTO_ESCALATE_JIRA=true
   ```
3. *(Optional) Bi-Directional Jira Webhook:*
   In Jira Settings → System → WebHooks, create a webhook pointing to:
   `https://<your-public-host>/integrations/jira/webhook`
   (use `ngrok http 8000` for local testing) and select **Issue → updated**.

### SMTP Settings (Gmail App Password or Mailtrap)
1. For **Gmail**: enable 2-Step Verification, create an **App Password** in Google Account Security, and set:
   ```env
   SUPPORTPILOT_SMTP_HOST=smtp.gmail.com
   SUPPORTPILOT_SMTP_PORT=587
   SUPPORTPILOT_SMTP_USERNAME=your-email@gmail.com
   SUPPORTPILOT_SMTP_PASSWORD=xxxx xxxx xxxx xxxx
   SUPPORTPILOT_SMTP_FROM=your-email@gmail.com
   SUPPORTPILOT_AUTO_EMAIL=true
   ```
2. For **Mailtrap** (safe sandbox testing without sending real emails), use Mailtrap's SMTP host (`sandbox.smtp.mailtrap.io`), port `587` or `2525`, and sandbox credentials.

---

## 2. Running the Application

```bash
# Start FastAPI backend + Admin & User web portals (http://127.0.0.1:8000/)
uvicorn app.main:app --reload

# Optional: Start Streamlit Operations Dashboard (http://localhost:8501/)
streamlit run app/dashboard.py
```

---

## 3. New & Upgraded API Endpoints

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `POST` | `/tickets/resolve` | Runs the 4-agent workflow, saves `ticket_responses` & `escalations`, and triggers background Jira/SMTP if enabled |
| `GET` | `/integrations/status` | Live Jira & SMTP configuration status, synced ticket count, emails sent today, and recent logs |
| `POST` | `/integrations/jira` | Creates a Jira Cloud issue (duplicate-safe) and persists to `jira_tickets` |
| `POST` | `/integrations/jira/{ticket_id}/sync` | Pulls live Jira status & assignee and updates SupportPilot `workflow_status` |
| `POST` | `/integrations/jira/{ticket_id}/comment` | Posts an ADF comment to the linked Jira issue |
| `POST` | `/integrations/jira/webhook` | Receives Jira Cloud webhook events to sync status changes back to SupportPilot |
| `POST` | `/integrations/email` | Sends HTML + plain-text SMTP notification and logs to `email_logs` |
| `GET` | `/escalations` | Lists escalated tickets with assigned team, reason, and linked Jira key |
| `GET` | `/activity` & `/tickets/{ticket_id}/activity` | Audit trail of all agent, engineer, Jira, and SMTP actions |
| `GET` | `/emails` | Audit log of sent/failed SMTP notifications |

---

## 4. Running the Test Suite

```bash
python -m unittest discover -s tests -v
```
