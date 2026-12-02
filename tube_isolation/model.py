"""Finite directed pipe-graph analysis.

A valve is a typed graph node.  A closed valve makes that node impassable.
At an open fork the model treats every outgoing branch as a possible token
route, so isolation is proved by enumerating all simple source-to-cup paths.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any, Iterable


def canonical_json(value: Any) -> str:
    """Deterministic JSON encoding used for document digests."""
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def digest(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


class GraphError(ValueError):
    """The registered graph or a valve reference is invalid."""


@dataclass(frozen=True)
class PathWitness:
    source: str
    target: str
    nodes: tuple[str, ...]
    edges: tuple[str, ...]
    pipes: tuple[str, ...]
    valves: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "target": self.target,
            "nodes": list(self.nodes),
            "edges": list(self.edges),
            "pipes": list(self.pipes),
            "valves": list(self.valves),
            "route": " -> ".join(self.pipes),
        }


@dataclass(frozen=True)
class BlockedEncounter:
    edge_id: str
    pipe: str
    from_node: str
    valve: str
    valve_label: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "edge_id": self.edge_id,
            "pipe": self.pipe,
            "from_node": self.from_node,
            "valve": self.valve,
            "valve_label": self.valve_label,
        }


class TubeGraph:
    """A validated directed pipe graph with canonical valve identities."""

    def __init__(self, document: dict[str, Any]):
        if not isinstance(document, dict):
            raise GraphError("graph document must be a JSON object")
        self.document = document
        self.title = document.get("title", "<untitled graph>")

        self.nodes: dict[str, dict[str, Any]] = {}
        for node in document.get("nodes", []):
            node_id = node.get("id")
            if not node_id:
                raise GraphError("node without id")
            if node_id in self.nodes:
                raise GraphError(f"duplicate node id: {node_id}")
            self.nodes[node_id] = node

        self.edges: dict[str, dict[str, Any]] = {}
        self.outgoing: dict[str, list[dict[str, Any]]] = {node_id: [] for node_id in self.nodes}
        for edge in document.get("edges", []):
            edge_id = edge.get("id")
            source = edge.get("from")
            target = edge.get("to")
            if not edge_id or source not in self.nodes or target not in self.nodes:
                raise GraphError(f"invalid edge: {edge!r}")
            if edge_id in self.edges:
                raise GraphError(f"duplicate edge id: {edge_id}")
            self.edges[edge_id] = edge
            self.outgoing[source].append(edge)
        for edges in self.outgoing.values():
            edges.sort(key=lambda e: e["id"])

        self.valves: dict[str, dict[str, Any]] = {}
        self.alias_to_canonical: dict[str, str] = {}
        for valve in document.get("valves", []):
            valve_id = valve.get("id")
            node = self.nodes.get(valve_id)
            if not valve_id or node is None or node.get("type") != "valve":
                raise GraphError(f"valve {valve_id!r} has no valve node")
            if valve_id in self.valves:
                raise GraphError(f"duplicate valve: {valve_id}")
            self.valves[valve_id] = valve
            names = [valve_id, valve.get("name", node.get("label", valve_id)), *valve.get("aliases", [])]
            for name in names:
                if not name:
                    continue
                existing = self.alias_to_canonical.get(name)
                if existing is not None and existing != valve_id:
                    raise GraphError(f"nameplate {name!r} maps to two valves: {existing}, {valve_id}")
                self.alias_to_canonical[name] = valve_id

    def resolve_valve(self, name: str) -> str:
        canonical = self.alias_to_canonical.get(name, name)
        if canonical not in self.valves:
            raise GraphError(f"unknown valve or nameplate: {name!r}")
        return canonical

    def resolve_valves(self, names: Iterable[str]) -> set[str]:
        return {self.resolve_valve(name) for name in names}

    def cup_node(self, cup_number: str) -> str:
        for node_id, node in self.nodes.items():
            if node.get("type") == "cup" and node.get("cup_number") == cup_number:
                return node_id
        raise GraphError(f"unknown protected cup number: {cup_number}")

    def source_node(self, token: str) -> str:
        matches = [
            node_id
            for node_id, node in self.nodes.items()
            if node.get("type") == "source" and node.get("token") == token
        ]
        if len(matches) != 1:
            raise GraphError(f"expected exactly one {token} source, found {matches}")
        return matches[0]

    def valve_public_name(self, valve_id: str) -> str:
        valve = self.valves[valve_id]
        return valve.get("name") or self.nodes[valve_id].get("label", valve_id)

    def route_analysis(
        self,
        source: str,
        target: str,
        closed_valves: Iterable[str] = (),
    ) -> tuple[list[PathWitness], list[BlockedEncounter]]:
        """Enumerate all simple routes and record attempts stopped by closed valves."""
        if source not in self.nodes or target not in self.nodes:
            raise GraphError("route source or target is not a graph node")
        closed = {self.resolve_valve(v) for v in closed_valves}
        paths: list[PathWitness] = []
        blocked: dict[tuple[str, str], BlockedEncounter] = {}

        def visit(
            current: str,
            visited: frozenset[str],
            node_path: tuple[str, ...],
            edge_path: tuple[str, ...],
            pipe_path: tuple[str, ...],
            valve_path: tuple[str, ...],
        ) -> None:
            if current == target:
                paths.append(
                    PathWitness(source, target, node_path, edge_path, pipe_path, valve_path)
                )
                return

            for edge in self.outgoing.get(current, []):
                nxt = edge["to"]
                pipe = edge.get("pipe", edge["id"])
                if nxt in visited:
                    continue

                next_is_closed_valve = (
                    self.nodes[nxt].get("type") == "valve" and nxt in closed
                )
                if next_is_closed_valve:
                    key = (edge["id"], nxt)
                    blocked.setdefault(
                        key,
                        BlockedEncounter(
                            edge_id=edge["id"],
                            pipe=pipe,
                            from_node=current,
                            valve=nxt,
                            valve_label=self.valve_public_name(nxt),
                        ),
                    )
                    continue

                next_valve_path = valve_path
                if self.nodes[nxt].get("type") == "valve":
                    next_valve_path = (*valve_path, nxt)
                visit(
                    nxt,
                    visited | {nxt},
                    (*node_path, nxt),
                    (*edge_path, edge["id"]),
                    (*pipe_path, pipe),
                    next_valve_path,
                )

        visit(source, frozenset({source}), (source,), (), (), ())
        return paths, list(blocked.values())

    def evaluate_cut(
        self,
        *,
        protected_source: str,
        target_cup: str,
        closed_valves: Iterable[str],
        required_source: str | None = None,
    ) -> dict[str, Any]:
        """Evaluate whether a closure cuts protected traffic without stopping required traffic."""
        closed = self.resolve_valves(closed_valves)
        baseline_paths, _ = self.route_analysis(protected_source, target_cup, set())
        residual_paths, blocked = self.route_analysis(
            protected_source, target_cup, closed
        )

        required: dict[str, Any] | None = None
        if required_source is not None:
            required_paths, required_blocked = self.route_analysis(
                required_source, target_cup, closed
            )
            required = {
                "source": required_source,
                "arrives": bool(required_paths),
                "path_count": len(required_paths),
                "routes": [p.to_dict() for p in required_paths],
                "blocked_encounters": [b.to_dict() for b in required_blocked],
            }

        baseline_valves = {v for path in baseline_paths for v in path.valves}
        relevant_closed = sorted(closed & baseline_valves)
        irrelevant_closed = sorted(closed - baseline_valves)

        result = {
            "schema": "tube-cut-evaluation/1",
            "graph_title": self.title,
            "target_cup_node": target_cup,
            "closed_valves": sorted(closed),
            "protected_source": protected_source,
            "baseline_protected_path_count": len(baseline_paths),
            "protected_reachable_after_closure": bool(residual_paths),
            "residual_path_count": len(residual_paths),
            "residual_paths": [p.to_dict() for p in residual_paths],
            "blocked_encounters": [b.to_dict() for b in blocked],
            "relevant_closed_valves": relevant_closed,
            "irrelevant_closed_valves": irrelevant_closed,
            "required_delivery": required,
            "cut_is_valid": (
                bool(baseline_paths)
                and not residual_paths
                and (required is None or required["arrives"])
            ),
        }
        return result

    def simulation_witness(
        self,
        *,
        record_id: str,
        witness_id: str,
        issued_at: str,
        token: str,
        source: str,
        target: str,
        closed_valves: Iterable[str],
    ) -> dict[str, Any]:
        paths, blocked = self.route_analysis(source, target, closed_valves)
        return {
            "document_type": "tube.simulation-witness/v1",
            "witness_id": witness_id,
            "record_id": record_id,
            "issued_at": issued_at,
            "method": "exhaustive enumeration of all directed fork choices",
            "token": token,
            "source": source,
            "target": target,
            "closed_valves": sorted(self.resolve_valves(closed_valves)),
            "arrived": bool(paths),
            "route_count": len(paths),
            "routes": [p.to_dict() for p in paths],
            "blocked_encounters": [b.to_dict() for b in blocked],
        }
