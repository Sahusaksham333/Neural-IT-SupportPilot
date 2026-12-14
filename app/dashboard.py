"""Streamlit Operations Dashboard for SupportPilot (Milestones 1–4)."""
from __future__ import annotations

import os
import pandas as pd
import requests
import streamlit as st

API_URL = os.getenv("SUPPORTPILOT_API_URL", "http://127.0.0.1:8000").rstrip("/")

st.set_page_config(page_title="SupportPilot – AI Ticket Resolution Agent", page_icon="🎫", layout="wide")
st.title("SupportPilot – AI Ticket Resolution Agent")
st.caption("Multi-agent ticket classification, RAG troubleshooting, Jira Cloud lifecycle management, and SMTP email automation")

try:
    health_resp = requests.get(f"{API_URL}/health", timeout=4)
    health_resp.raise_for_status()
    health = health_resp.json()
    st.caption(f"API status: {health.get('status', 'unknown')} · {API_URL}")
except requests.RequestException:
    st.error(f"SupportPilot API is unavailable at {API_URL}. Start it with: `uvicorn app.main:app --reload`")
    st.stop()

new_tab, integrations_tab, analytics_tab, system_tab = st.tabs([
    "New Ticket & Multi-Agent",
    "Jira & SMTP Integrations",
    "Analytics & Escalations",
    "System Status",
])

with new_tab:
    with st.form("ticket_form"):
        c_left, c_right = st.columns(2)
        with c_left:
            requester_name = st.text_input("Requester name", placeholder="John Doe")
            subject = st.text_input("Ticket subject", placeholder="VPN connection fails after sign-in")
            business_impact = st.selectbox("Business impact", ["low", "medium", "high", "critical"], index=1)
        with c_right:
            requester_email = st.text_input("Requester email", placeholder="john.doe@company.com")
            language = st.selectbox("Ticket language", ["auto", "en", "de"])
            action = st.radio("Workflow mode", ["Full Multi-Agent Resolution", "Classify Ticket Only"], horizontal=True)
        body = st.text_area(
            "Ticket description",
            height=170,
            placeholder="Describe symptoms, affected users, error messages, and steps already attempted.",
        )
        submitted = st.form_submit_button("Process Ticket", type="primary")

    if submitted:
        if len(subject.strip()) < 3 or len(body.strip()) < 5:
            st.warning("Enter a subject of at least 3 characters and a description of at least 5 characters.")
        else:
            endpoint = "/tickets/resolve" if action == "Full Multi-Agent Resolution" else "/tickets/predict"
            payload = {
                "subject": subject,
                "body": body,
                "language": language,
                "requester_name": requester_name or None,
                "requester_email": requester_email or None,
                "business_impact": business_impact,
            }
            try:
                with st.spinner("Running SupportPilot agents..."):
                    response = requests.post(f"{API_URL}{endpoint}", json=payload, timeout=200)
                response.raise_for_status()
                st.session_state["last_ticket_result"] = response.json()
            except requests.RequestException as exc:
                st.error(f"Ticket processing failed: {exc}")

    result = st.session_state.get("last_ticket_result")
    if result:
        ticket_id = result["ticket_id"]
        st.subheader(f"Ticket Analysis · {ticket_id}")
        cols = st.columns(5)
        for col, key in zip(cols[:3], ["queue", "type", "priority"]):
            pred = result.get("predictions", {}).get(key, {})
            with col:
                st.metric(key.title(), pred.get("label") or result.get("assigned_team") or "Not trained")
                if pred.get("confidence") is not None:
                    st.caption(f"Confidence: {pred['confidence']:.1%}")
        with cols[3]:
            st.metric("Escalation", "Required" if result.get("escalated") else "Not flagged")
        with cols[4]:
            conf = float(result.get("confidence_score") or 0.0)
            st.metric("AI Confidence", f"{conf:.0%}")

        if result.get("escalation_reasons"):
            st.warning("Escalation flags: " + ", ".join(result["escalation_reasons"]))

        if result.get("agent_trace"):
            st.subheader("Multi-Agent Workflow Trace")
            for step in result["agent_trace"]:
                st.markdown(f"- **{step.get('agent')}** (`{step.get('status')}`): {step.get('message')}")

        if result.get("response_draft"):
            st.subheader("AI Resolution Draft (Human Review Required)")
            st.text_area("Draft", value=result["response_draft"], height=220, key="draft_view")

        if result.get("sources"):
            st.subheader("Retrieved Knowledge Base Sources")
            for source in result["sources"]:
                with st.expander(f"{source.get('source')} · chunk {source.get('chunk')} · distance {source.get('distance')}"):
                    st.write(source.get("text"))

        st.subheader("One-Click Enterprise Actions")
        act1, act2, act3 = st.columns([1, 1, 2])
        with act1:
            if st.button("Create Jira Issue", key="btn_jira_create"):
                try:
                    r = requests.post(f"{API_URL}/integrations/jira", json={"ticket_id": ticket_id}, timeout=20)
                    r.raise_for_status()
                    data = r.json()
                    st.success(f"Jira Issue: {data.get('key')} ({data.get('url')})")
                except requests.RequestException as exc:
                    st.error(f"Jira error: {exc.response.text if exc.response is not None else exc}")
        with act2:
            if st.button("Sync Jira Status", key="btn_jira_sync"):
                try:
                    r = requests.post(f"{API_URL}/integrations/jira/{ticket_id}/sync", timeout=20)
                    r.raise_for_status()
                    st.success(f"Synced: {r.json()}")
                except requests.RequestException as exc:
                    st.error(f"Sync error: {exc.response.text if exc.response is not None else exc}")
        with act3:
            email_to = st.text_input("Recipient email", value=requester_email if submitted else "", key="quick_email_to")
            if st.button("Send Email Update", key="btn_send_email"):
                try:
                    r = requests.post(
                        f"{API_URL}/integrations/email",
                        json={"ticket_id": ticket_id, "recipient": email_to or None, "event_type": "resolution_draft"},
                        timeout=20,
                    )
                    r.raise_for_status()
                    st.success(f"Email sent to {r.json().get('recipient')}")
                except requests.RequestException as exc:
                    st.error(f"SMTP error: {exc.response.text if exc.response is not None else exc}")

with integrations_tab:
    if st.button("Refresh Integration Status"):
        st.rerun()
    try:
        status_data = requests.get(f"{API_URL}/integrations/status", timeout=8).json()
        jira_info = status_data.get("jira", {})
        smtp_info = status_data.get("smtp", {})

        c1, c2 = st.columns(2)
        with c1:
            st.subheader("Jira Cloud Integration")
            st.metric("Status", "Configured" if jira_info.get("configured") else "Not Configured")
            st.write(f"**Project Key:** `{jira_info.get('project_key') or '—'}` | **Issue Type:** `{jira_info.get('issue_type')}`")
            st.write(f"**Auto-Escalate to Jira:** `{jira_info.get('auto_escalate')}` | **Synced Tickets:** `{jira_info.get('synced_tickets', 0)}`")
        with c2:
            st.subheader("SMTP Email Automation")
            st.metric("Status", "Configured" if smtp_info.get("configured") else "Not Configured")
            st.write(f"**SMTP Host:** `{smtp_info.get('host') or '—'}:{smtp_info.get('port')}` | **Auto-Email:** `{smtp_info.get('auto_email')}`")
            st.write(f"**Emails Sent Today:** `{smtp_info.get('emails_sent_today', 0)}` | **Total Sent:** `{smtp_info.get('emails_sent_total', 0)}`")

        st.subheader("Linked Jira Tickets")
        jira_rows = status_data.get("recent_jira_tickets", [])
        if jira_rows:
            st.dataframe(pd.DataFrame(jira_rows), use_container_width=True, hide_index=True)
        else:
            st.info("No Jira tickets created yet.")

        st.subheader("Recent Email Notifications")
        email_rows = status_data.get("recent_emails", [])
        if email_rows:
            st.dataframe(pd.DataFrame(email_rows), use_container_width=True, hide_index=True)
        else:
            st.info("No emails sent yet.")
    except requests.RequestException as exc:
        st.error(f"Could not load integration status: {exc}")

with analytics_tab:
    if st.button("Refresh Analytics"):
        st.rerun()
    try:
        metrics = requests.get(f"{API_URL}/analytics", timeout=8).json()
        c1, c2, c3, c4, c5 = st.columns(5)
        c1.metric("Tickets Today", metrics.get("tickets_today", 0), delta=f"Total: {metrics['total_tickets']}")
        c2.metric("AI Resolution Rate", f"{metrics.get('ai_resolution_rate', 0)}%")
        c3.metric("Avg Response Time", f"{metrics.get('avg_processing_time_sec', 0)}s", delta="Target <5s")
        sat = metrics.get("user_satisfaction_pct")
        c4.metric("User Satisfaction", f"{sat}%" if sat is not None else "—", delta="Target ≥85%")
        c5.metric("Escalated Tickets", metrics["escalated_tickets"])

        daily = metrics.get("daily_volume", [])
        if daily:
            st.subheader("7-Day Ticket Volume & Resolution Trend")
            df_daily = pd.DataFrame(daily).set_index("label")[["received", "resolved"]]
            st.line_chart(df_daily)

        csv_resp = requests.get(f"{API_URL}/analytics/export", timeout=8)
        if csv_resp.ok:
            st.download_button("Export Analytics CSV Report", csv_resp.text, file_name="supportpilot_analytics_report.csv", mime="text/csv")

        wf = metrics.get("escalation_workflow", {})
        st.subheader("Escalation Workflow Funnel")
        w1, w2, w3, w4 = st.columns(4)
        w1.metric("1. AI Classification", wf.get("ai_classified", 0))
        w2.metric("2. AI Resolution Attempt", wf.get("ai_resolution_attempt", 0))
        w3.metric("3. Human Agent Review", wf.get("human_agent_review", 0))
        w4.metric("4. Resolution Validation", wf.get("resolution_validation", 0))

        left, right = st.columns(2)
        with left:
            st.write("**Queue Distribution**")
            st.dataframe(pd.DataFrame(metrics.get("queues", [])), use_container_width=True, hide_index=True)
        with right:
            st.write("**Priority Distribution**")
            st.dataframe(pd.DataFrame(metrics.get("priorities", [])), use_container_width=True, hide_index=True)

        st.write("**Recent Tickets (with Jira Links)**")
        st.dataframe(pd.DataFrame(metrics.get("recent_tickets", [])), use_container_width=True, hide_index=True)

        esc_data = requests.get(f"{API_URL}/escalations", timeout=8).json().get("escalations", [])
        if esc_data:
            st.subheader("Active Escalations")
            st.dataframe(pd.DataFrame(esc_data), use_container_width=True, hide_index=True)
    except requests.RequestException as exc:
        st.error(f"Could not load analytics: {exc}")

with system_tab:
    services = health.get("services", {})
    st.write("**Multi-Agent Orchestrator**")
    st.json(services.get("multi_agent", {}))
    st.write("**Classifier Artifacts**")
    st.json(services.get("classifier", {}))
    st.write("**Knowledge Retrieval**")
    st.json(services.get("retriever", {}))
    st.write("**Ollama LLM**")
    st.json(services.get("ollama", {}))
