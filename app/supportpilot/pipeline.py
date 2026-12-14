"""Ticket prediction, multi-agent RAG resolution, and escalation policy."""
from __future__ import annotations

import time
from typing import Any

from .agents import LANGGRAPH_AVAILABLE, MultiAgentOrchestrator
from .classifier import ClassifierService
from .generator import OllamaGenerator
from .policy import escalation_reason
from .retriever import KnowledgeRetriever


class TicketPipeline:
    def __init__(self):
        self.classifier = ClassifierService()
        self.retriever = KnowledgeRetriever()
        self.generator = OllamaGenerator()
        self.orchestrator = MultiAgentOrchestrator(
            classifier=self.classifier,
            retriever=self.retriever,
            generator=self.generator,
        )

    def predict(self, subject: str, body: str) -> dict[str, Any]:
        started = time.perf_counter()
        text = f"{subject.strip()}\n\n{body.strip()}".strip()
        predictions = {target: self.classifier.predict(target, text) for target in ("queue", "type", "priority")}
        # Run the existing TextCNN checkpoint side-by-side when it is available.
        predictions["textcnn_queue"] = self.classifier.predict_textcnn(text)
        tags = self.classifier.predict_tags(text, top_k=3)
        reasons = escalation_reason(subject, body, predictions.get("priority", {}), predictions)
        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
        return {
            "predictions": predictions,
            "tags": tags,
            "escalated": bool(reasons),
            "escalation_reasons": reasons,
            "model_health": self.classifier.health(),
            "processing_time_ms": elapsed_ms,
        }

    def resolve(
        self,
        subject: str,
        body: str,
        language: str = "auto",
        business_impact: str = "medium",
    ) -> dict[str, Any]:
        """Run the 4-agent resolution workflow (Diagnosis -> Retrieval -> Resolution -> Escalation)."""
        return self.orchestrator.run(
            subject=subject,
            body=body,
            language=language,
            business_impact=business_impact,
        )

    def health(self) -> dict[str, Any]:
        return {
            "classifier": self.classifier.health(),
            "retriever": self.retriever.health(),
            "ollama": self.generator.health(),
            "multi_agent": {
                "ready": True,
                "engine": "langgraph" if LANGGRAPH_AVAILABLE else "builtin_orchestrator",
                "agents": [
                    "Diagnosis Agent",
                    "Knowledge Retrieval Agent",
                    "Resolution Generation Agent",
                    "Escalation Agent",
                ],
            },
        }
