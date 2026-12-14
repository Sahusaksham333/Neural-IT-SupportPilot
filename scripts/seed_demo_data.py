"""Seed realistic demo tickets, Jira links, escalations, emails, and feedback for Milestone 4 dashboards."""
from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.supportpilot.db import (
    connect,
    init_db,
    log_activity,
    log_email,
    save_escalation,
    save_feedback,
    save_jira_ticket,
    save_ticket,
    save_ticket_response,
)

DEMO_TICKETS = [
    # (day_offset, subject, body, queue, priority, ttype, status, escalated, conf, ms, req_name, req_email, rating)
    (6, "Corporate VPN timeout on port 4500", "Unable to connect to corporate VPN from home Wi-Fi. Error: Connection timed out.", "Network Team", "High", "Incident", "Resolved", True, 0.91, 2140, "Aarav Sharma", "aarav.sharma@company.com", 5),
    (6, "Outlook keeps prompting for MFA password", "After quarterly password rotation, Outlook desktop asks for credentials repeatedly.", "Identity & Access", "Medium", "Request", "Resolved", False, 0.94, 1680, "Priya Verma", "priya.verma@company.com", 5),
    (6, "Printer on 3rd floor offline", "HP LaserJet shows offline status for all finance laptops.", "Hardware & Endpoint", "Low", "Incident", "Resolved", False, 0.89, 1920, "Rohan Mehta", "rohan.mehta@company.com", 4),
    (6, "Install VS Code & Python 3.11", "Need approved developer tools installed on new onboarding laptop.", "Software & Apps", "Low", "Request", "Resolved", False, 0.96, 1450, "Neha Kapoor", "neha.kapoor@company.com", 5),
    (5, "Suspicious phishing email from fake HR portal", "Multiple employees received a password-reset link from an external domain.", "Security Operations", "Critical", "Incident", "Resolved", True, 0.93, 2410, "Vikram Joshi", "vikram.joshi@company.com", 5),
    (5, "Wi-Fi drops in Conference Room B", "Signal disconnects every 15 minutes during client video calls.", "Network Team", "High", "Problem", "Resolved", True, 0.87, 2650, "Ananya Iyer", "ananya.iyer@company.com", 4),
    (5, "Teams audio not detecting USB headset", "Microphone works in browser but not inside Microsoft Teams desktop app.", "Software & Apps", "Medium", "Incident", "Resolved", False, 0.92, 1810, "Kabir Nair", "kabir.nair@company.com", 5),
    (5, "Locked Active Directory account", "Account locked after 5 failed login attempts following travel.", "Identity & Access", "High", "Request", "Resolved", False, 0.95, 1320, "Sneha Reddy", "sneha.reddy@company.com", 5),
    (5, "SAP invoice export throws 502 error", "Monthly billing report export times out with gateway error.", "Billing & Finance", "High", "Incident", "Resolved", True, 0.84, 3120, "Deepak Gupta", "deepak.gupta@company.com", 4),
    (4, "Docker Desktop WSL2 engine fails to start", "WSL2 backend exits with code 1 after Windows security patch.", "Software & Apps", "Medium", "Problem", "Resolved", False, 0.90, 2280, "Siddharth Rao", "siddharth.rao@company.com", 5),
    (4, "Laptop battery draining in 45 minutes", "Dell Latitude battery health dropped to 38% after BIOS update.", "Hardware & Endpoint", "Medium", "Incident", "Resolved", False, 0.88, 1950, "Meera Nair", "meera.nair@company.com", 4),
    (4, "DNS resolution failure for internal GitLab", "git.corp.local returns NXDOMAIN over split-tunnel VPN.", "Network Team", "High", "Incident", "Resolved", True, 0.91, 2540, "Arjun Malhotra", "arjun.malhotra@company.com", 5),
    (4, "Slack SSO redirect loop on macOS", "Clicking Sign in with Okta redirects back to login screen.", "Identity & Access", "Medium", "Incident", "Resolved", False, 0.93, 1740, "Divya Singh", "divya.singh@company.com", 5),
    (4, "Request Figma Enterprise seat upgrade", "Design team needs 3 additional editor licenses for Q4 sprint.", "Software & Apps", "Low", "Change", "Resolved", False, 0.97, 1390, "Karan Patel", "karan.patel@company.com", 5),
    (3, "Production API latency spike on EU cluster", "Response times jumped from 200ms to 4.5s for all EU users.", "Network Team", "Critical", "Incident", "Resolved", True, 0.92, 2890, "Ishaan Verma", "ishaan.verma@company.com", 5),
    (3, "Excel macro blocked by security policy", "Trusted finance workbook shows security risk banner.", "Software & Apps", "Medium", "Request", "Resolved", False, 0.90, 1610, "Pooja Kulkarni", "pooja.kulkarni@company.com", 4),
    (3, "External monitor flickers over USB-C dock", "4K display goes black intermittently when charging.", "Hardware & Endpoint", "Low", "Incident", "Resolved", False, 0.86, 2050, "Rahul Deshmukh", "rahul.deshmukh@company.com", 4),
    (3, "Reset Authenticator MFA on new phone", "Switched to a new mobile device and need MFA re-enrollment.", "Identity & Access", "High", "Request", "Resolved", False, 0.96, 1290, "Tanvi Shah", "tanvi.shah@company.com", 5),
    (3, "Jira project permission request", "Need Admin role on SupportPilot board for sprint automation.", "Software & Apps", "Low", "Change", "Resolved", False, 0.95, 1420, "Manish Tiwari", "manish.tiwari@company.com", 5),
    (2, "Firewall blocking outbound SMTP port 587", "Automated notification service gets connection refused on port 587.", "Network Team", "High", "Problem", "Resolved", True, 0.89, 2710, "Nikhil Bansal", "nikhil.bansal@company.com", 5),
    (2, "MacBook trackpad unresponsive after sleep", "Requires hard reboot to restore pointer movement.", "Hardware & Endpoint", "Medium", "Incident", "Resolved", False, 0.85, 2110, "Ritika Jain", "ritika.jain@company.com", 3),
    (2, "Shared drive quota exceeded on Engineering NAS", "Build artifacts failing to upload due to 99% disk usage.", "Hardware & Endpoint", "High", "Incident", "Resolved", True, 0.91, 2480, "Varun Khanna", "varun.khanna@company.com", 5),
    (2, "Zoom screen sharing greyed out on Wayland", "Linux workstation cannot share screen during standup.", "Software & Apps", "Low", "Incident", "Resolved", False, 0.93, 1790, "Aditi Mishra", "aditi.mishra@company.com", 4),
    (2, "Unauthorized SSH login alert on staging VM", "SIEM triggered brute-force alert from unknown IP range.", "Security Operations", "Critical", "Incident", "In Progress", True, 0.95, 2320, "Gaurav Saxena", "gaurav.saxena@company.com", None),
    (1, "VPN split-tunnel routing drops internal Jira", "Can reach public sites but corporate Jira times out.", "Network Team", "High", "Incident", "Resolved", True, 0.90, 2240, "Shreya Bose", "shreya.bose@company.com", 5),
    (1, "New hire laptop provisioning checklist", "Prepare standard engineering laptop with VPN, Slack, and IDE.", "Hardware & Endpoint", "Medium", "Change", "Resolved", False, 0.94, 1580, "Harsh Vardhan", "harsh.vardhan@company.com", 5),
    (1, "Password expired on Linux jump host", "SSH key rejected due to expired LDAP shadow password.", "Identity & Access", "Medium", "Request", "Resolved", False, 0.95, 1490, "Nisha Agarwal", "nisha.agarwal@company.com", 5),
    (1, "PostgreSQL connection pool exhausted", "Analytics service throws too many clients already error.", "Software & Apps", "High", "Problem", "In Progress", True, 0.88, 2940, "Pranav Kulkarni", "pranav.kulkarni@company.com", None),
    (1, "Duplicate invoice charged on corporate card", "Cloud vendor billed twice for November subscription.", "Billing & Finance", "Medium", "Request", "Resolved", False, 0.91, 1870, "Kavita Menon", "kavita.menon@company.com", 4),
    (0, "Corporate VPN failing after Windows 11 update", "IKEv2 client fails with error 809 immediately after patch KB504.", "Network Team", "High", "Incident", "In Progress", True, 0.92, 2190, "Saksham Sahu", "saksham.sahu@company.com", 5),
    (0, "Reset SSO password for Salesforce CRM", "Sales rep unable to sign into Salesforce before client demo.", "Identity & Access", "High", "Request", "Resolved", False, 0.96, 1340, "Simran Kaur", "simran.kaur@company.com", 5),
    (0, "Chrome high memory usage on analytics portal", "Browser tab freezes when exporting large CSV datasets.", "Software & Apps", "Medium", "Incident", "Resolved", False, 0.90, 1760, "Yash Choudhary", "yash.choudhary@company.com", 4),
    (0, "Suspected malware attachment quarantined", "Endpoint defender flagged invoice_final.zip in shared inbox.", "Security Operations", "Critical", "Incident", "Open", True, 0.94, 2430, "Komal Bhatia", "komal.bhatia@company.com", None),
    (0, "Office Wi-Fi certificate renewal warning", "macOS displays untrusted RADIUS server certificate prompt.", "Network Team", "Medium", "Problem", "Open", False, 0.89, 1980, "Devansh Dubey", "devansh.dubey@company.com", None),
    (0, "Request JetBrains PyCharm Pro license", "Data science engineer needs renewal for annual IDE license.", "Software & Apps", "Low", "Request", "Resolved", False, 0.97, 1260, "Tanya Srivastava", "tanya.srivastava@company.com", 5),
]


def seed_demo_data() -> dict[str, int]:
    """Insert realistic 7-day SupportPilot demo records idempotently."""
    init_db()
    now = datetime.now(timezone.utc)

    # Clear previous DEMO- records so re-seeding is clean and never duplicates
    with connect() as conn:
        conn.execute("DELETE FROM tickets WHERE ticket_id LIKE 'DEMO-%'")

    jira_counter = 101
    created_tickets = 0
    created_jira = 0
    created_escalations = 0
    created_emails = 0
    created_feedback = 0

    for idx, row in enumerate(DEMO_TICKETS, start=1):
        (
            day_offset, subject, body, queue, priority, ttype, wf_status,
            escalated, conf, proc_ms, req_name, req_email, rating
        ) = row
        ts = (now - timedelta(days=day_offset, hours=(idx % 8), minutes=(idx * 7) % 55)).isoformat()
        ticket_id = f"DEMO-2026-{idx:03d}"

        trace = [
            {"agent": "Diagnosis Agent", "status": "completed", "timestamp": ts, "message": f"Classified for {queue} (priority: {priority})"},
            {"agent": "Knowledge Retrieval Agent", "status": "completed", "timestamp": ts, "message": "Found 3 relevant knowledge base article(s)"},
            {"agent": "Resolution Generation Agent", "status": "completed", "timestamp": ts, "message": "Generated contextual troubleshooting steps"},
            {
                "agent": "Escalation Agent",
                "status": "escalated" if escalated else "resolved_ready",
                "timestamp": ts,
                "message": (
                    f"Escalated to {queue} (confidence: {round(conf * 100)}%)"
                    if escalated
                    else f"Resolution validated (confidence: {round(conf * 100)}%)"
                ),
            },
        ]

        draft = (
            f"Recommended troubleshooting steps for {subject}:\n"
            f"1. Verify network/service configuration and restart the affected client.\n"
            f"2. Clear cached credentials or session tokens and retry authentication.\n"
            f"3. Confirm firewall/policy rules with {queue} if the issue persists."
        )

        save_ticket({
            "ticket_id": ticket_id,
            "created_at": ts,
            "subject": subject,
            "body": body,
            "language": "en",
            "queue": queue,
            "priority": priority,
            "type": ttype,
            "tags": [{"tag": queue.split()[0].lower(), "confidence": conf}],
            "status": "pending_human_review" if escalated else "draft_ready_for_review",
            "workflow_status": wf_status,
            "escalated": escalated,
            "response_draft": draft,
            "sources": [{"source": "IT_Hardware_Software_Troubleshooting_FAQ_300_QA.pdf", "chunk": idx % 12, "distance": 0.21, "text": draft}],
            "predictions": {
                "queue": {"available": True, "label": queue, "confidence": conf},
                "priority": {"available": True, "label": priority, "confidence": round(conf - 0.03, 2)},
                "type": {"available": True, "label": ttype, "confidence": round(min(0.99, conf + 0.02), 2)},
            },
            "model_status": json.dumps({"seeded_demo": True}),
            "requester_name": req_name,
            "requester_email": req_email,
            "business_impact": priority.lower() if priority.lower() in {"low", "medium", "high", "critical"} else "medium",
            "contact_method": "Email",
            "confidence_score": conf,
            "agent_trace": trace,
            "processing_time_ms": float(proc_ms),
        })
        created_tickets += 1

        save_ticket_response(ticket_id, draft, confidence_score=conf, agent_trace=trace)
        log_activity(ticket_id, f"Multi-agent resolution completed ({queue})", "Multi-Agent Orchestrator")

        if escalated:
            esc_status = "Resolved" if wf_status == "Resolved" else "Open"
            reason = "possible_security_incident" if "Security" in queue else "high_predicted_priority"
            save_escalation(ticket_id, queue, reason, status=esc_status)
            created_escalations += 1

            issue_key = f"SP-{jira_counter}"
            jira_counter += 1
            jira_status = "Done" if wf_status == "Resolved" else ("In Progress" if wf_status == "In Progress" else "To Do")
            save_jira_ticket(
                ticket_id=ticket_id,
                jira_issue_key=issue_key,
                jira_issue_id=str(10000 + jira_counter),
                jira_status=jira_status,
                jira_url=f"https://neuralforgeg4333.atlassian.net/browse/{issue_key}",
                assignee=queue,
                priority=priority,
            )
            log_activity(ticket_id, f"Synced Jira issue {issue_key} ({jira_status})", "Jira Integration")
            created_jira += 1

        if idx % 2 == 0 or escalated:
            event_type = "escalated" if escalated else "resolution_draft"
            log_email(ticket_id, req_email, f"[SupportPilot #{ticket_id}] {subject}", event_type=event_type, status="sent")
            created_emails += 1

        if rating is not None:
            save_feedback(ticket_id, rating=rating, comment="Clear and fast resolution steps.")
            created_feedback += 1

    return {
        "seeded": True,
        "tickets": created_tickets,
        "jira_tickets": created_jira,
        "escalations": created_escalations,
        "emails": created_emails,
        "feedback": created_feedback,
    }


if __name__ == "__main__":
    summary = seed_demo_data()
    print("Seeded SupportPilot demo dataset:", json.dumps(summary, indent=2))
