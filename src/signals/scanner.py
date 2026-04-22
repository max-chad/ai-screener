from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from src.semantics.claim_graph import annotate_claim_graph
from src.semantics.dspy_pipeline import annotate_feature_semantics
from src.signals.hypothesis_engine import generate_hypotheses
from src.signals.scenario_parser import parse_market_features
from src.strategies.semantic_risk_monitor import generate_semantic_risk_monitor_rows
from src.strategies.structural_monitor import annotate_structural_relations, generate_structural_monitor_rows


class IngestorProtocol(Protocol):
    def ingest(self, limit: int = 50) -> list[dict]:
        ...


@dataclass(slots=True)
class InefficiencyScanner:
    ingestor: IngestorProtocol
    semantic_pipeline: Any | None = None

    def scan(self, limit: int = 50) -> list[dict]:
        bundles = self.ingestor.ingest(limit=limit)
        features = parse_market_features(bundles)
        features = annotate_feature_semantics(features, self.semantic_pipeline)
        features = annotate_claim_graph(features)
        features = annotate_structural_relations(features)
        hypotheses = generate_hypotheses(features)
        structural_rows = generate_structural_monitor_rows(features)
        semantic_risk_rows = generate_semantic_risk_monitor_rows(features)
        return [*hypotheses, *structural_rows, *semantic_risk_rows]
