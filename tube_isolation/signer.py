"""Signer role.

The signer is the only component that opens the internal graph cabinet.  It
binds every capability or leak report to one content-addressed intake record.
"""

from __future__ import annotations

import hashlib
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

WORKSPACE = Path(__file__).resolve().parent.parent
if str(WORKSPACE) not in sys.path:
    sys.path.insert(0, str(WORKSPACE))

import intake  # noqa: E402

from .model import TubeGraph, digest  # noqa: E402


def iso(at: datetime) -> str:
    return at.isoformat(timespec="seconds")


def verify_document(document: dict[str, Any]) -> bool:
    """Verify a document's canonical-content digest."""
    if not isinstance(document, dict) or "digest" not in document:
        return False
    expected = document["digest"]
    unsigned = {key: value for key, value in document.items() if key != "digest"}
    return digest(unsigned) == expected


def seal_document(document: dict[str, Any]) -> dict[str, Any]:
    document["digest"] = digest(document)
    return document


class SignerService:
    def __init__(self, store: str | Path, signer_id: str = "signer:internal-draftsman"):
        self.store = Path(store)
        self.signer_id = signer_id

    def get_artifact(self, record_id: str) -> dict[str, Any]:
        return intake.get(self.store, record_id)

    def load_graph(self, record_id: str) -> tuple[TubeGraph, dict[str, Any], str]:
        artifact = self.get_artifact(record_id)
        try:
            graph_text = artifact["files"]["graph.json"]
        except KeyError as exc:
            raise KeyError(f"intake record {record_id} has no graph.json") from exc
        graph = TubeGraph(json.loads(graph_text))
        return graph, artifact, graph_text

    def alias_directory(self, record_id: str) -> dict[str, str]:
        graph, _, _ = self.load_graph(record_id)
        return dict(graph.alias_to_canonical)

    def _planned_valves(self, graph: TubeGraph, closed_handles: list[str]) -> list[dict[str, Any]]:
        planned = []
        for requested in closed_handles:
            canonical = graph.resolve_valve(requested)
            valve = graph.valves[canonical]
            planned.append(
                {
                    "canonical": canonical,
                    "public_name": graph.valve_public_name(canonical),
                    "requested_nameplate": requested,
                    "owner": valve.get("owner"),
                    "nameplates": [
                        canonical,
                        valve.get("name", graph.nodes[canonical].get("label", canonical)),
                        *valve.get("aliases", []),
                    ],
                }
            )
        return planned

    def public_disclosure(
        self,
        *,
        graph: TubeGraph,
        cup_number: str,
        planned_valves: list[dict[str, Any]],
        lease: dict[str, Any] | None,
    ) -> dict[str, Any]:
        return {
            "document_type": "tube.external-disclosure/v1",
            "protected_cup_number": cup_number,
            "approved_sealed_handles": [item["public_name"] for item in planned_valves],
            "valid_lease": lease,
        }

    def assess(
        self,
        record_id: str,
        request: dict[str, Any],
        at: datetime,
    ) -> dict[str, Any]:
        """Assess one actual warehoused graph version and proposed closure."""
        graph, artifact, graph_text = self.load_graph(record_id)
        cup_number = request["target_cup_number"]
        cup_node = graph.cup_node(cup_number)
        protected_source = graph.source_node(request.get("protected_token", "red"))
        required_source = graph.source_node(request.get("required_token", "blue")) if request.get("required_token") else None
        closed_handles = list(request.get("closed_handles", []))
        planned_valves = self._planned_valves(graph, closed_handles)
        closed_canonical = [item["canonical"] for item in planned_valves]

        evaluation = graph.evaluate_cut(
            protected_source=protected_source,
            target_cup=cup_node,
            closed_valves=closed_canonical,
            required_source=required_source,
        )

        disclosure = self.public_disclosure(
            graph=graph,
            cup_number=cup_number,
            planned_valves=planned_valves,
            lease=request.get("lease"),
        )

        body: dict[str, Any] = {
            "document_type": "tube.isolation-assessment/v1",
            "issued_by": self.signer_id,
            "issued_at": iso(at),
            "intake": {
                "store": str(self.store),
                "record_id": record_id,
                "name": artifact["name"],
                "revision": artifact["revision"],
                "graph_file": "graph.json",
                "graph_sha256": hashlib.sha256(graph_text.encode("utf-8")).hexdigest(),
            },
            "request": request,
            "target": {"cup_node": cup_node, "cup_number": cup_number},
            "protected": {
                "token": request.get("protected_token", "red"),
                "source_node": protected_source,
            },
            "required_delivery": (
                {"token": request.get("required_token", "blue"), "source_node": required_source}
                if required_source
                else None
            ),
            "planned_closed_valves": planned_valves,
            "evaluation": evaluation,
            "decision": "capable" if evaluation["cut_is_valid"] else "not_capable",
            "disclosure": disclosure,
            "access_boundary": {
                "internal_graph_reader": self.signer_id,
                "external_visible_fields": [
                    "protected_cup_number",
                    "approved_sealed_handles",
                    "valid_lease",
                ],
                "withheld_from_external": [
                    "nodes",
                    "edges",
                    "pipe ids",
                    "residual route details",
                    "other tenants' hidden pipe locations",
                ],
            },
        }
        body["assessment_id"] = "CAP-" + digest(
            {"record_id": record_id, "request": request, "evaluation": evaluation}
        )[:20]
        return seal_document(body)

    def replay_token(
        self,
        record_id: str,
        *,
        token: str,
        target_cup_number: str,
        closed_handles: list[str],
        at: datetime,
        witness_id: str | None = None,
    ) -> dict[str, Any]:
        """Run the exhaustive pipe-by-pipe fork witness for one token color."""
        graph, artifact, _ = self.load_graph(record_id)
        source = graph.source_node(token)
        target = graph.cup_node(target_cup_number)
        witness = graph.simulation_witness(
            record_id=record_id,
            witness_id=witness_id or ("WIT-" + digest(
                {"record_id": record_id, "token": token, "target": target, "closed_handles": closed_handles}
            )[:18]),
            issued_at=iso(at),
            token=token,
            source=source,
            target=target,
            closed_valves=closed_handles,
        )
        witness["intake_name"] = artifact["name"]
        witness["intake_revision"] = artifact["revision"]
        return seal_document(witness)


def public_brief_from_assessment(assessment: dict[str, Any], certificate_id: str | None = None) -> dict[str, Any]:
    brief = dict(assessment["disclosure"])
    brief["document_type"] = "tube.external-clearance/v1"
    if certificate_id:
        brief["certificate_id"] = certificate_id
    brief["assessment_id"] = assessment["assessment_id"]
    brief["assessment_digest"] = assessment["digest"]
    return brief
