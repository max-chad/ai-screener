from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from src.semantics import annotate_claim_graph
from src.signals.hypothesis_engine import generate_hypotheses
from src.signals.scenario_parser import parse_market_features
from src.strategies import annotate_structural_relations, generate_structural_monitor_rows


class IngestorProtocol(Protocol):
    def ingest(self, limit: int = 50) -> list[dict]:
        ...


@dataclass(slots=True)
class InefficiencyScanner:
    ingestor: IngestorProtocol

    def scan(self, limit: int = 50) -> list[dict]:
        bundles = self.ingestor.ingest(limit=limit)
        features = annotate_structural_relations(annotate_claim_graph(parse_market_features(bundles)))
        return [*generate_hypotheses(features), *generate_structural_monitor_rows(features)]
