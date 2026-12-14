"""Comprehensive unit & API tests for SupportPilot Milestones 1–4.

Covers:
- Full SQLite schema (tickets, ticket_responses, jira_tickets, escalations, activity_logs, email_logs)
- 4-Agent MultiAgentOrchestrator (Diagnosis, Retrieval, Resolution, Escalation)
- Jira Cloud REST API v3 creation, duplicate prevention, status sync, comments, and webhook sync
- SMTP HTML + plain-text email automation, BackgroundTasks, and email audit logging
- Analytics & Integrations status endpoints via FastAPI TestClient
"""
from __future__ import annotations

import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

# Allow tests to run in lightweight CI environments without PyTorch/Transformers/ChromaDB installed.
for _opt_mod in ("torch", "torch.nn", "torch.nn.functional", "transformers", "chromadb", "sentence_transformers"):
    if _opt_mod not in sys.modules:
        try:
            __import__(_opt_mod)
        except ImportError:
            _m = types.ModuleType(_opt_mod)
            _m.__path__ = []
            if _opt_mod == "torch":
                _m.cuda = types.SimpleNamespace(is_available=lambda: False)
                _m.device = lambda x: x
                _m.no_grad = lambda: (lambda fn: fn)
            if _opt_mod == "torch.nn":
                _m.Module = object
            if _opt_mod == "transformers":
                _m.AutoModelForSequenceClassification = object
                _m.AutoTokenizer = object
            if _opt_mod == "sentence_transformers":
                _m.SentenceTransformer = object
            sys.modules[_opt_mod] = _m
if "torch" in sys.modules and "torch.nn" in sys.modules:
    sys.modules["torch"].nn = sys.modules["torch.nn"]
if "torch.nn" in sys.modules and "torch.nn.functional" in sys.modules:
    sys.modules["torch.nn"].functional = sys.modules["torch.nn.functional"]

from fastapi.testclient import TestClient


class TestSupportPilotIntegrationsAndAgents(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmpdir.name) / "test_supportpilot.db"

        # Point SupportPilot DB to an isolated temp SQLite file
        import app.supportpilot.config as config_mod
        import app.supportpilot.db as db_mod

        self._orig_config_db = config_mod.DB_PATH
        self._orig_db_path = db_mod.DB_PATH
        config_mod.DB_PATH = self.db_path
        db_mod.DB_PATH = self.db_path
        db_mod.init_db()

        # Set test Jira & SMTP env vars (all network calls are mocked)
        self._env_patch = patch.dict(
            os.environ,
            {
                "SUPPORTPILOT_JIRA_BASE_URL": "https://demo.atlassian.net",
                "SUPPORTPILOT_JIRA_EMAIL": "bot@demo.com",
                "SUPPORTPILOT_JIRA_API_TOKEN": "fake-token-123",
                "SUPPORTPILOT_JIRA_PROJECT_KEY": "SUP",
                "SUPPORTPILOT_JIRA_ISSUE_TYPE": "Task",
                "SUPPORTPILOT_JIRA_WEBHOOK_SECRET": "wh-secret-99",
                "SUPPORTPILOT_AUTO_ESCALATE_JIRA": "false",
                "SUPPORTPILOT_SMTP_HOST": "smtp.example.com",
                "SUPPORTPILOT_SMTP_PORT": "587",
                "SUPPORTPILOT_SMTP_USERNAME": "support@demo.com",
                "SUPPORTPILOT_SMTP_PASSWORD": "app-password",
                "SUPPORTPILOT_SMTP_FROM": "support@demo.com",
                "SUPPORTPILOT_AUTO_EMAIL": "false",
            },
            clear=False,
        )
        self._env_patch.start()

        from app.main import app, pipeline

        # Stub heavy ML/LLM calls so tests run fast and deterministically
        self._orig_predict = pipeline.classifier.predict
        self._orig_textcnn = pipeline.classifier.predict_textcnn
        self._orig_tags = pipeline.classifier.predict_tags
        self._orig_search = pipeline.retriever.search
        self._orig_draft = pipeline.generator.draft

        pipeline.classifier.predict = lambda target, text: {
            "queue": {"available": True, "label": "Network Team", "confidence": 0.91},
            "type": {"available": True, "label": "Incident", "confidence": 0.88},
            "priority": {"available": True, "label": "High", "confidence": 0.86},
        }[target]
        pipeline.classifier.predict_textcnn = lambda text: {"available": False, "label": None, "confidence": None}
        pipeline.classifier.predict_tags = lambda text, top_k=3: [{"tag": "vpn", "confidence": 0.92}]
        pipeline.retriever.search = lambda query, top_k=4: [
            {"source": "sample_vpn_troubleshooting.md", "chunk": 0, "distance": 0.24, "text": "Verify UDP 500/4500 and restart VPN client."}
        ]
        pipeline.generator.draft = lambda **kwargs: "1. Check corporate firewall ports 500/4500.\n2. Restart VPN client."

        self.client = TestClient(app)

    def tearDown(self) -> None:
        from app.main import pipeline
        import app.supportpilot.config as config_mod
        import app.supportpilot.db as db_mod

        pipeline.classifier.predict = self._orig_predict
        pipeline.classifier.predict_textcnn = self._orig_textcnn
        pipeline.classifier.predict_tags = self._orig_tags
        pipeline.retriever.search = self._orig_search
        pipeline.generator.draft = self._orig_draft

        self._env_patch.stop()
        config_mod.DB_PATH = self._orig_config_db
        db_mod.DB_PATH = self._orig_db_path
        self._tmpdir.cleanup()

    def test_multi_agent_resolve_persists_escalation_response_and_activity(self) -> None:
        resp = self.client.post(
            "/tickets/resolve",
            json={
                "subject": "VPN Connection Failing on Corporate Network",
                "body": "Unable to connect to VPN since this morning. Error: Connection timed out.",
                "requester_name": "John Doe",
                "requester_email": "john.doe@company.com",
                "business_impact": "high",
            },
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        ticket_id = data["ticket_id"]

        self.assertTrue(data["escalated"])
        self.assertEqual(data["assigned_team"], "Network Team")
        self.assertGreater(data["confidence_score"], 0.7)
        self.assertEqual(len(data["agent_trace"]), 4)
        self.assertEqual(
            [s["agent"] for s in data["agent_trace"]],
            ["Diagnosis Agent", "Knowledge Retrieval Agent", "Resolution Generation Agent", "Escalation Agent"],
        )

        # Verify escalation and activity log endpoints
        esc = self.client.get("/escalations").json()["escalations"]
        self.assertEqual(len(esc), 1)
        self.assertEqual(esc[0]["ticket_id"], ticket_id)
        self.assertEqual(esc[0]["assigned_team"], "Network Team")

        acts = self.client.get(f"/tickets/{ticket_id}/activity").json()["activities"]
        self.assertGreaterEqual(len(acts), 1)

    @patch("app.supportpilot.integrations.requests.post")
    @patch("app.supportpilot.integrations.requests.get")
    def test_jira_lifecycle_create_dedupe_sync_comment_and_webhook(self, mock_get: MagicMock, mock_post: MagicMock) -> None:
        # 1. Create a ticket first
        ticket_id = self.client.post(
            "/tickets/resolve",
            json={
                "subject": "VPN timeout on Windows 11",
                "body": "Corporate VPN times out on port 4500.",
                "requester_name": "Jane Smith",
                "requester_email": "jane@company.com",
            },
        ).json()["ticket_id"]

        # 2. Mock Jira create response
        create_resp = MagicMock(ok=True, status_code=201)
        create_resp.json.return_value = {"id": "10042", "key": "SUP-42"}
        mock_post.return_value = create_resp

        r1 = self.client.post("/integrations/jira", json={"ticket_id": ticket_id})
        self.assertEqual(r1.status_code, 200)
        self.assertEqual(r1.json()["key"], "SUP-42")
        self.assertTrue(r1.json()["created"])

        # 3. Duplicate call should NOT call Jira again
        r2 = self.client.post("/integrations/jira", json={"ticket_id": ticket_id})
        self.assertEqual(r2.status_code, 200)
        self.assertTrue(r2.json()["already_exists"])
        self.assertEqual(mock_post.call_count, 1)

        # 4. Sync Jira status -> In Progress
        sync_resp = MagicMock(ok=True, status_code=200)
        sync_resp.json.return_value = {
            "fields": {"status": {"name": "In Progress"}, "assignee": {"displayName": "Alice Engineer"}}
        }
        mock_get.return_value = sync_resp

        r_sync = self.client.post(f"/integrations/jira/{ticket_id}/sync")
        self.assertEqual(r_sync.status_code, 200)
        self.assertEqual(r_sync.json()["workflow_status"], "In Progress")

        # 5. Add Jira comment
        comment_resp = MagicMock(ok=True, status_code=201)
        comment_resp.json.return_value = {"id": "555"}
        mock_post.return_value = comment_resp
        r_comment = self.client.post(
            f"/integrations/jira/{ticket_id}/comment",
            json={"comment": "Escalated with diagnostic logs."},
        )
        self.assertEqual(r_comment.status_code, 200)
        self.assertTrue(r_comment.json()["commented"])

        # 6. Webhook with wrong secret -> 403
        r_bad = self.client.post(
            "/integrations/jira/webhook",
            json={"issue": {"key": "SUP-42", "fields": {"status": {"name": "Done"}}}},
            headers={"X-SupportPilot-Webhook-Secret": "wrong"},
        )
        self.assertEqual(r_bad.status_code, 403)

        # 7. Webhook with valid secret -> Resolved
        r_ok = self.client.post(
            "/integrations/jira/webhook",
            json={"issue": {"key": "SUP-42", "fields": {"status": {"name": "Done"}}}},
            headers={"X-SupportPilot-Webhook-Secret": "wh-secret-99"},
        )
        self.assertEqual(r_ok.status_code, 200)
        self.assertEqual(r_ok.json()["workflow_status"], "Resolved")

        ticket = self.client.get(f"/tickets/{ticket_id}").json()
        self.assertEqual(ticket["workflow_status"], "Resolved")
        self.assertEqual(ticket["jira_ticket"]["jira_issue_key"], "SUP-42")
        self.assertEqual(ticket["jira_ticket"]["jira_status"], "Done")

    @patch("app.supportpilot.integrations.smtplib.SMTP")
    def test_smtp_email_automation_and_status_endpoint(self, mock_smtp: MagicMock) -> None:
        ticket_id = self.client.post(
            "/tickets/resolve",
            json={
                "subject": "Outlook keeps prompting for password",
                "body": "After password change, Outlook desktop keeps asking for credentials.",
                "requester_name": "Sam Patel",
                "requester_email": "sam.patel@company.com",
            },
        ).json()["ticket_id"]

        r_email = self.client.post(
            "/integrations/email",
            json={"ticket_id": ticket_id, "event_type": "resolution_draft"},
        )
        self.assertEqual(r_email.status_code, 200)
        self.assertTrue(r_email.json()["sent"])
        self.assertEqual(r_email.json()["recipient"], "sam.patel@company.com")
        mock_smtp.return_value.__enter__.return_value.send_message.assert_called_once()

        # Verify integration status & analytics reflect the sent email
        status = self.client.get("/integrations/status").json()
        self.assertTrue(status["jira"]["configured"])
        self.assertTrue(status["smtp"]["configured"])
        self.assertEqual(status["smtp"]["emails_sent_total"], 1)

        analytics = self.client.get("/analytics").json()
        self.assertEqual(analytics["total_tickets"], 1)
        self.assertEqual(analytics["emails_sent_total"], 1)
        self.assertIn("escalation_workflow", analytics)



    def test_milestone4_analytics_feedback_escalation_patch_and_csv_export(self) -> None:
        r_res = self.client.post(
            "/tickets/resolve",
            json={
                "subject": "VPN disconnects every 10 minutes",
                "body": "Corporate VPN drops constantly on Wi-Fi.",
                "requester_name": "Alex Rivera",
                "requester_email": "alex@company.com",
                "business_impact": "high",
            },
        )
        self.assertEqual(r_res.status_code, 200)
        ticket_id = r_res.json()["ticket_id"]
        # Verify <5s end-to-end SLA target
        self.assertLess(r_res.json()["processing_time_ms"], 5000.0)

        # Submit user satisfaction feedback (5/5 -> 100% satisfied >= 85% target)
        fb = self.client.post(
            f"/tickets/{ticket_id}/feedback",
            json={"rating": 5, "comment": "Quick and accurate steps!"},
        )
        self.assertEqual(fb.status_code, 200)
        self.assertTrue(fb.json()["satisfied"])

        # Resolve the escalation via PATCH /escalations/{id}
        escs = self.client.get("/escalations").json()["escalations"]
        self.assertGreaterEqual(len(escs), 1)
        esc_id = escs[0]["escalation_id"]
        patch_r = self.client.patch(f"/escalations/{esc_id}", json={"status": "Resolved"})
        self.assertEqual(patch_r.status_code, 200)
        self.assertEqual(patch_r.json()["status"], "Resolved")

        # Verify enriched Milestone 4 analytics
        m = self.client.get("/analytics").json()
        self.assertEqual(m["tickets_today"], 1)
        self.assertEqual(m["resolved_tickets"], 1)
        self.assertEqual(m["user_satisfaction_pct"], 100.0)
        self.assertEqual(len(m["daily_volume"]), 7)
        self.assertGreaterEqual(m["sla_under_5s_pct"], 99.0)

        # Verify CSV export
        csv_r = self.client.get("/analytics/export")
        self.assertEqual(csv_r.status_code, 200)
        self.assertIn("ticket_id,created_at,subject", csv_r.text)
        self.assertIn(ticket_id, csv_r.text)

        # Verify health uptime
        h = self.client.get("/health").json()
        self.assertGreaterEqual(h["uptime_seconds"], 0.0)


if __name__ == "__main__":
    unittest.main()
