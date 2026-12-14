"""Multi-Agent Resolution Framework (PDF Milestone 3 & Architecture Section 8).

Coordinates four specialized agents:
1. DiagnosisAgent           -> Ticket classification, severity/priority, team routing
2. KnowledgeRetrievalAgent  -> Semantic RAG search over the vector knowledge base
3. ResolutionGenerationAgent -> Contextual step-by-step troubleshooting response
4. EscalationAgent          -> Confidence validation, escalation rules, team assignment

Uses LangGraph StateGraph when `langgraph` is installed, with an identical
zero-dependency sequential/conditional fallback so local execution always works.
"""
from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any, TypedDict

from .classifier import ClassifierService
from .generator import OllamaGenerator
from .policy import escalation_reason
from .retriever import KnowledgeRetriever

try:
    from langgraph.graph import END, StateGraph  # type: ignore
    LANGGRAPH_AVAILABLE = True
except Exception:
    END = None
    StateGraph = None
    LANGGRAPH_AVAILABLE = False


class AgentWorkflowState(TypedDict, total=False):
    subject: str
    body: str
    language: str
    business_impact: str
    predictions: dict[str, Any]
    tags: list[dict[str, Any]]
    model_health: dict[str, Any]
    sources: list[dict[str, Any]]
    response_draft: str
    generation_error: str | None
    escalated: bool
    escalation_reasons: list[str]
    assigned_team: str
    confidence_score: float
    status: str
    agent_trace: list[dict[str, Any]]
    processing_time_ms: float


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _infer_assigned_team(subject: str, body: str, queue_label: str | None) -> str:
    if queue_label and queue_label.lower() not in {"unavailable", "unknown", "unclassified"}:
        return queue_label
    combined = f"{subject} {body}".lower()
    if any(k in combined for k in ("vpn", "wifi", "wi-fi", "network", "dns", "firewall", "internet", "proxy")):
        return "Network Team"
    if any(k in combined for k in ("breach", "phishing", "malware", "security", "ransomware", "unauthorized")):
        return "Security Operations"
    if any(k in combined for k in ("password", "login", "mfa", "sso", "account", "access", "locked")):
        return "Identity & Access Team"
    if any(k in combined for k in ("laptop", "printer", "monitor", "hardware", "battery", "keyboard", "mouse")):
        return "Hardware & Endpoint Team"
    if any(k in combined for k in ("install", "software", "license", "crash", "update", "outlook", "teams")):
        return "Software & Applications Team"
    return "IT Support Desk"


class MultiAgentOrchestrator:
    """Orchestrates Diagnosis -> Retrieval -> Resolution -> Escalation agents."""

    def __init__(
        self,
        classifier: ClassifierService,
        retriever: KnowledgeRetriever,
        generator: OllamaGenerator,
    ) -> None:
        self.classifier = classifier
        self.retriever = retriever
        self.generator = generator
        self._graph = self._compile_langgraph() if LANGGRAPH_AVAILABLE else None

    def _compile_langgraph(self):
        graph = StateGraph(AgentWorkflowState)
        graph.add_node("diagnosis_agent", self.diagnosis_agent)
        graph.add_node("retrieval_agent", self.retrieval_agent)
        graph.add_node("resolution_agent", self.resolution_agent)
        graph.add_node("escalation_agent", self.escalation_agent)

        graph.set_entry_point("diagnosis_agent")
        graph.add_edge("diagnosis_agent", "retrieval_agent")
        graph.add_edge("retrieval_agent", "resolution_agent")
        graph.add_edge("resolution_agent", "escalation_agent")
        graph.add_edge("escalation_agent", END)
        return graph.compile()

    def diagnosis_agent(self, state: AgentWorkflowState) -> AgentWorkflowState:
        subject = state.get("subject", "")
        body = state.get("body", "")
        text = f"{subject.strip()}\n\n{body.strip()}".strip()

        predictions = {
            target: self.classifier.predict(target, text)
            for target in ("queue", "type", "priority")
        }
        predictions["textcnn_queue"] = self.classifier.predict_textcnn(text)
        tags = self.classifier.predict_tags(text, top_k=3)
        queue_label = predictions.get("queue", {}).get("label")
        priority_label = predictions.get("priority", {}).get("label") or state.get("business_impact", "medium")
        assigned_team = _infer_assigned_team(subject, body, queue_label)

        trace = list(state.get("agent_trace") or [])
        trace.append({
            "agent": "Diagnosis Agent",
            "status": "completed",
            "timestamp": _now_iso(),
            "message": f"Classified issue for {assigned_team} (priority: {priority_label})",
        })

        return {
            **state,
            "predictions": predictions,
            "tags": tags,
            "assigned_team": assigned_team,
            "model_health": self.classifier.health(),
            "agent_trace": trace,
        }

    def retrieval_agent(self, state: AgentWorkflowState) -> AgentWorkflowState:
        query = f"{state.get('subject', '')}\n\n{state.get('body', '')}"
        sources = self.retriever.search(query)

        trace = list(state.get("agent_trace") or [])
        trace.append({
            "agent": "Knowledge Retrieval Agent",
            "status": "completed",
            "timestamp": _now_iso(),
            "message": f"Found {len(sources)} relevant knowledge base article(s)",
        })
        return {**state, "sources": sources, "agent_trace": trace}

    def resolution_agent(self, state: AgentWorkflowState) -> AgentWorkflowState:
        draft = None
        generation_error = None
        try:
            draft = self.generator.draft(
                subject=state.get("subject", ""),
                body=state.get("body", ""),
                language=state.get("language", "auto"),
                predicted=state.get("predictions", {}),
                sources=state.get("sources", []),
            )
        except Exception as exc:
            generation_error = str(exc)

        if draft is None:
            draft = (
                "SupportPilot could not generate a grounded response because the local LLM is unavailable. "
                "Please review the ticket manually and confirm the appropriate troubleshooting steps."
            )

        trace = list(state.get("agent_trace") or [])
        trace.append({
            "agent": "Resolution Generation Agent",
            "status": "completed" if generation_error is None else "fallback",
            "timestamp": _now_iso(),
            "message": (
                "Generated contextual troubleshooting steps"
                if generation_error is None
                else f"Used manual-review fallback ({generation_error[:80]})"
            ),
        })
        return {
            **state,
            "response_draft": draft,
            "generation_error": generation_error,
            "agent_trace": trace,
        }

    def escalation_agent(self, state: AgentWorkflowState) -> AgentWorkflowState:
        predictions = state.get("predictions") or {}
        sources = state.get("sources") or []
        reasons = list(
            escalation_reason(
                state.get("subject", ""),
                state.get("body", ""),
                predictions.get("priority", {}),
                predictions,
            )
        )
        if state.get("business_impact") == "critical":
            reasons.append("critical_business_impact")
        if not sources:
            reasons.append("no_knowledge_sources_retrieved")
        if state.get("generation_error") or "could not generate a grounded response" in (state.get("response_draft") or ""):
            reasons.append("response_generation_unavailable")

        # Compute composite confidence score (0.0 - 1.0)
        conf_signals: list[float] = []
        for target in ("queue", "priority", "type"):
            pred = predictions.get(target, {})
            if isinstance(pred, dict) and pred.get("available") and pred.get("confidence") is not None:
                conf_signals.append(float(pred["confidence"]))
        if sources:
            # Convert Chroma distance into a bounded relevance proxy
            distances = [float(s["distance"]) for s in sources if s.get("distance") is not None]
            if distances:
                best_rel = max(0.0, min(1.0, 1.0 - (min(distances) / 2.0)))
                conf_signals.append(best_rel)
            else:
                conf_signals.append(0.75)
        if state.get("generation_error") is None and "could not generate a grounded response" not in (state.get("response_draft") or ""):
            conf_signals.append(0.85)
        confidence_score = round(sum(conf_signals) / len(conf_signals), 3) if conf_signals else 0.0

        unique_reasons = sorted(set(reasons))
        escalated = bool(unique_reasons)
        status = "pending_human_review" if escalated else "draft_ready_for_review"

        trace = list(state.get("agent_trace") or [])
        trace.append({
            "agent": "Escalation Agent",
            "status": "escalated" if escalated else "resolved_ready",
            "timestamp": _now_iso(),
            "message": (
                f"Escalated to {state.get('assigned_team', 'IT Support')} (confidence: {round(confidence_score * 100)}%, flags: {', '.join(unique_reasons)})"
                if escalated
                else f"Resolution validated (confidence: {round(confidence_score * 100)}%, ready for automated delivery)"
            ),
        })

        return {
            **state,
            "escalated": escalated,
            "escalation_reasons": unique_reasons,
            "confidence_score": confidence_score,
            "status": status,
            "agent_trace": trace,
        }

    def run(
        self,
        subject: str,
        body: str,
        language: str = "auto",
        business_impact: str = "medium",
    ) -> dict[str, Any]:
        started = time.perf_counter()
        initial: AgentWorkflowState = {
            "subject": subject,
            "body": body,
            "language": language,
            "business_impact": business_impact,
            "agent_trace": [],
        }
        if self._graph is not None:
            result = self._graph.invoke(initial)
        else:
            state = self.diagnosis_agent(initial)
            state = self.retrieval_agent(state)
            state = self.resolution_agent(state)
            result = self.escalation_agent(state)

        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
        result["processing_time_ms"] = elapsed_ms
        return dict(result)
