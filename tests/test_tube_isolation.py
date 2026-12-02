#!/usr/bin/env python3
"""Regression tests for the intake-bound tube isolation workflow."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import intake  # noqa: E402
from tube_isolation.model import TubeGraph  # noqa: E402
from tube_isolation.office import (  # noqa: E402
    CertificationDenied,
    ControlHandoverError,
    ExhibitionOffice,
)
from tube_isolation.signer import SignerService, verify_document  # noqa: E402

TZ = timezone(timedelta(hours=8))


def at(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, day, hour, minute, tzinfo=TZ)


def load_graph(name: str) -> TubeGraph:
    return TubeGraph(json.loads((ROOT / "graphs" / name / "graph.json").read_text(encoding="utf-8")))


def register_graph(store: Path, source: str, name: str, revision: str) -> str:
    return intake.register(store, ROOT / "graphs" / source, name, revision)["record"]


class GraphAnalysisTests(unittest.TestCase):
    def test_busy_graph_requires_k_or_both_branches(self) -> None:
        graph = load_graph("busy-v1")
        cup = graph.cup_node("BLUE-CUP-204")

        open_red, _ = graph.route_analysis("A_RED", cup, [])
        self.assertEqual(2, len(open_red))

        k_red, blocked_k = graph.route_analysis("A_RED", cup, ["K"])
        self.assertEqual([], k_red)
        self.assertEqual({"K"}, {b.valve for b in blocked_k})

        lr_red, blocked_lr = graph.route_analysis("A_RED", cup, ["L", "R"])
        self.assertEqual([], lr_red)
        self.assertEqual({"L", "R"}, {b.valve for b in blocked_lr})

        only_l_red, _ = graph.route_analysis("A_RED", cup, ["L"])
        self.assertEqual(1, len(only_l_red))
        self.assertIn("P-BUSY-RIGHT-CUP", only_l_red[0].pipes)

        blue_under_k, _ = graph.route_analysis("B_BLUE", cup, ["K"])
        self.assertEqual(1, len(blue_under_k))
        self.assertEqual(("P-BUSY-BLUE-DIRECT",), blue_under_k[0].pipes)

    def test_same_name_new_revision_bypasses_old_single_valve_method(self) -> None:
        v1 = load_graph("daily-v1")
        v2 = load_graph("daily-v2")
        cup = v2.cup_node("BLUE-CUP-DAILY-01")

        v1_evaluation = v1.evaluate_cut(
            protected_source="A_DAILY_RED", target_cup=cup, closed_valves=["D"], required_source="B_DAILY_BLUE"
        )
        self.assertTrue(v1_evaluation["cut_is_valid"])

        v2_evaluation = v2.evaluate_cut(
            protected_source="A_DAILY_RED", target_cup=cup, closed_valves=["D"], required_source="B_DAILY_BLUE"
        )
        self.assertFalse(v2_evaluation["cut_is_valid"])
        self.assertEqual(1, v2_evaluation["residual_path_count"])
        self.assertIn("P-DAILY-BYPASS-AFTER-D", v2_evaluation["residual_paths"][0]["pipes"])

    def test_nameplate_aliases_resolve_to_one_canonical_valve(self) -> None:
        graph = load_graph("alias-day-v1")
        self.assertEqual("L9", graph.resolve_valve("铭牌甲-左"))
        self.assertEqual("L9", graph.resolve_valve("A-LEFT-ALIAS"))
        self.assertEqual("R9", graph.resolve_valve("B-RIGHT-ALIAS"))
        self.assertEqual("K9", graph.resolve_valve("公共闸 K9"))
        with self.assertRaises(Exception):
            graph.resolve_valve("NOT-A-VALVE")


class SignerIntakeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.store = Path(self.temp.name) / "cabinet"
        self.daily_v1 = register_graph(self.store, "daily-v1", "daily-red-valve", "1")
        self.daily_v2 = register_graph(self.store, "daily-v2", "daily-red-valve", "2")
        self.signer = SignerService(self.store)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_assessment_is_record_bound_signed_and_minimal_external_view(self) -> None:
        request = {
            "target_cup_number": "BLUE-CUP-DAILY-01",
            "protected_token": "red",
            "required_token": "blue",
            "closed_handles": ["D"],
            "lease": {"lease_id": "L1", "start": "2026-12-02T08:00:00+08:00", "end": "2026-12-02T08:30:00+08:00"},
        }
        capable = self.signer.assess(self.daily_v1, request, at(2, 8))
        self.assertEqual("capable", capable["decision"])
        self.assertTrue(verify_document(capable))
        self.assertEqual(self.daily_v1, capable["intake"]["record_id"])
        self.assertEqual("1", capable["intake"]["revision"])

        external = capable["disclosure"]
        self.assertEqual(
            {"document_type", "protected_cup_number", "approved_sealed_handles", "valid_lease"},
            set(external),
        )
        external_text = json.dumps(external, ensure_ascii=False)
        self.assertNotIn("P-DAILY-A-D", external_text)
        self.assertNotIn("P-DAILY-BYPASS-AFTER-D", external_text)
        self.assertNotIn("bypass", external_text.lower())
        self.assertNotIn("pipe", external_text.lower())

        stale_method = self.signer.assess(self.daily_v2, request, at(2, 8, 20))
        self.assertEqual("not_capable", stale_method["decision"])
        self.assertTrue(verify_document(stale_method))
        self.assertIn("P-DAILY-BYPASS-AFTER-D", stale_method["evaluation"]["residual_paths"][0]["pipes"])

    def test_replay_witness_uses_exact_closed_set(self) -> None:
        witness = self.signer.replay_token(
            self.daily_v1,
            token="red",
            target_cup_number="BLUE-CUP-DAILY-01",
            closed_handles=["Class-Red-Valve"],
            at=at(2, 8, 8),
        )
        self.assertTrue(verify_document(witness))
        self.assertEqual(["D"], witness["closed_valves"])
        self.assertFalse(witness["arrived"])


class OfficeLifecycleTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.store = Path(self.temp.name) / "cabinet"
        self.record = register_graph(self.store, "daily-v1", "daily-red-valve", "1")
        self.signer = SignerService(self.store)
        self.cup = "BLUE-CUP-DAILY-01"
        self.lease = {
            "lease_id": "LEASE-TEST-DAILY",
            "party": "EXTERNAL-CLASS-TEST",
            "start": at(2, 8).isoformat(timespec="seconds"),
            "end": at(2, 8, 30).isoformat(timespec="seconds"),
            "scope": "test shift",
        }
        self.office = ExhibitionOffice(self.signer.alias_directory(self.record))
        self.office.register_lease(self.lease, at(2, 7, 50))
        self.office.ensure_control("D", "TENANT-A", "D")

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_view_only_consent_blocks_certificate_until_real_handover_and_seal(self) -> None:
        self.office.record_consent(
            at(2, 7, 55), lease_id=self.lease["lease_id"], party="TENANT-A",
            handle="D", level="view_only",
        )
        with self.assertRaises(ControlHandoverError) as ctx:
            self.office.hand_over_control(
                at(2, 8), lease_id=self.lease["lease_id"], handle="D",
                from_party="TENANT-A", to_holder="EXHIBITION-OFFICE",
            )
        self.assertEqual("VIEW_ONLY_CONSENT_CANNOT_TRANSFER_CONTROL", ctx.exception.code)

        capability = self.signer.assess(
            self.record,
            {
                "target_cup_number": self.cup,
                "protected_token": "red",
                "required_token": "blue",
                "closed_handles": ["D"],
                "lease": self.lease,
            },
            at(2, 8),
        )
        witness = self.signer.replay_token(
            self.record, token="red", target_cup_number=self.cup,
            closed_handles=["D"], at=at(2, 8, 1),
        )
        pending_blue = {
            "receipt_id": "PENDING", "cup_number": self.cup,
            "observed_at_destination": False, "lease_id": self.lease["lease_id"],
        }
        with self.assertRaises(CertificationDenied):
            self.office.issue_isolation_certificate(
                at(2, 8, 3), capability=capability, red_witness=witness,
                blue_receipt=pending_blue, lease_id=self.lease["lease_id"],
            )

        self.office.record_consent(
            at(2, 8, 5), lease_id=self.lease["lease_id"], party="TENANT-A",
            handle="D", level="handover",
        )
        custody = self.office.hand_over_control(
            at(2, 8, 6), lease_id=self.lease["lease_id"], handle="D",
            from_party="TENANT-A", to_holder="EXHIBITION-OFFICE",
        )
        seal = self.office.close_with_seal(
            at(2, 8, 7), handle="D", seal_id="SEAL-TEST-D", operator="tester",
            lease_id=self.lease["lease_id"],
        )
        red = self.signer.replay_token(
            self.record, token="red", target_cup_number=self.cup,
            closed_handles=["D"], at=at(2, 8, 8),
        )
        blue = self.office.record_chip_delivery(
            at(2, 8, 9), token="blue", token_id="BLUE-TEST-1", cup_number=self.cup,
            lease_id=self.lease["lease_id"],
        )
        certificate = self.office.issue_isolation_certificate(
            at(2, 8, 10), capability=capability, red_witness=red,
            blue_receipt=blue, lease_id=self.lease["lease_id"],
            class_credential_id="CLASS-TEST-START",
        )
        clearance = self.office.external_clearance(certificate)
        check = self.office.verify_external_clearance(clearance, at(2, 8, 12))
        self.assertTrue(check["ok"], check)

        # Lease expiry and subsequent return are independently visible.
        expired = self.office.verify_external_clearance(clearance, at(2, 8, 31))
        self.assertFalse(expired["ok"])

        self.office.remove_seal_and_open(
            at(2, 8, 35), handle="D", seal_id=seal["seal_id"], operator="tester", reason="end"
        )
        returned = self.office.return_handle(
            at(2, 8, 36), handle="D", to_party="TENANT-A", lease_id=self.lease["lease_id"]
        )
        self.assertEqual("control-return-receipt/v1", returned["document_type"])
        self.assertEqual("TENANT-A", self.office.controls["D"]["custody_holder"])
        self.assertEqual(custody["receipt_id"], self.office.controls["D"]["custody_receipt_id"] or custody["receipt_id"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
