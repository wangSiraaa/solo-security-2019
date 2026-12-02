#!/usr/bin/env python3
"""End-to-end executable case for the intake-bound tube isolation workflow.

Run:

    python3 run_case.py

It registers four graph versions through the existing intake cabinet, exercises
the version-bypass and view-only failure, chooses and executes the K-boundary
busy-day regime, and runs a second alias/lease joint-seal lifecycle.  All
machine-readable evidence is written under case-output/.
"""

from __future__ import annotations

import json
import shutil
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import intake  # noqa: E402
from tube_isolation.office import (  # noqa: E402
    CertificationDenied,
    ControlHandoverError,
    ExhibitionOffice,
    lease_is_active,
)
from tube_isolation.signer import SignerService, verify_document  # noqa: E402

TZ = timezone(timedelta(hours=8))
OUT = ROOT / "case-output"


def ts(month: int, day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, month, day, hour, minute, tzinfo=TZ)


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def public_lease(lease: dict[str, Any]) -> dict[str, Any]:
    return {
        "lease_id": lease["lease_id"],
        "party": lease["party"],
        "start": lease["start"],
        "end": lease["end"],
        "scope": lease["scope"],
    }


def register_graphs() -> tuple[Path, dict[str, str]]:
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    store = OUT / "cabinet"
    specs = [
        ("daily_v1", "graphs/daily-v1", "daily-red-valve", "1"),
        ("daily_v2", "graphs/daily-v2", "daily-red-valve", "2"),
        ("busy_v1", "graphs/busy-v1", "busy-harbor-relay", "2026-12-02"),
        ("alias_v1", "graphs/alias-day-v1", "alias-valve-lease", "2026-12-02"),
    ]
    records: dict[str, str] = {}
    registrations = []
    for key, source, name, revision in specs:
        result = intake.register(store, ROOT / source, name, revision)
        records[key] = result["record"]
        registrations.append(
            {
                "key": key,
                "name": name,
                "revision": revision,
                "record_id": result["record"],
                "manifest": result["manifest"],
            }
        )
    write_json(OUT / "intake-registrations.json", registrations)
    return store, records


def expected_failure(label: str, operation: Callable[[], Any]) -> dict[str, Any]:
    try:
        result = operation()
    except CertificationDenied as exc:
        return {"label": label, "expected_failure": True, "kind": "certification_denied", "denial": exc.denial}
    except ControlHandoverError as exc:
        return {
            "label": label,
            "expected_failure": True,
            "kind": "control_handover_refused",
            "code": exc.code,
            "reasons": exc.reasons,
        }
    raise AssertionError(f"{label}: expected an operational refusal but operation succeeded: {result!r}")


def run_daily(store: Path, records: dict[str, str]) -> dict[str, Any]:
    signer = SignerService(store)
    rec_v1 = records["daily_v1"]
    rec_v2 = records["daily_v2"]
    cup = "BLUE-CUP-DAILY-01"
    lease = {
        "lease_id": "LEASE-DAILY-CLASS-0800-0830",
        "party": "EXTERNAL-CLASS-DAILY",
        "kind": "external-class",
        "start": ts(12, 2, 8, 0).isoformat(timespec="seconds"),
        "end": ts(12, 2, 8, 30).isoformat(timespec="seconds"),
        "scope": "daily borrowed blue cup and one class-approved red valve",
        "cup_number": cup,
        "class_wide_permission_id": "CLASS-PERM-DAILY-D-FULL",
        "purchased_access_slots": [
            {"slot_id": "SLOT-DAILY-0800-0830", "handles": ["D"], "entitlement": "close the one class-approved red valve"}
        ],
    }
    office = ExhibitionOffice(signer.alias_directory(rec_v1))
    office.register_lease(lease, ts(12, 2, 7, 50))
    office.ensure_control("D", owner="TENANT-A", public_name="甲班红路阀 D")
    office.record_consent(
        ts(12, 2, 7, 55),
        lease_id=lease["lease_id"],
        party="TENANT-A",
        handle="D",
        level="view_only",
        consent_id="CONSENT-DAILY-A-VIEW",
        evidence="A signed inspection/observation permission only; no handle transfer.",
    )

    request_v1 = {
        "request_id": "REQ-DAILY-V1-CLOSE-D",
        "target_cup_number": cup,
        "protected_token": "red",
        "required_token": "blue",
        "closed_handles": ["D"],
        "lease": public_lease(lease),
    }
    capability_v1 = signer.assess(rec_v1, request_v1, ts(12, 2, 8, 0))
    assert capability_v1["decision"] == "capable", capability_v1["evaluation"]

    view_handover = expected_failure(
        "A view-only consent must not transfer D",
        lambda: office.hand_over_control(
            ts(12, 2, 8, 0),
            lease_id=lease["lease_id"],
            handle="D",
            from_party="TENANT-A",
            to_holder="EXHIBITION-OFFICE",
        ),
    )

    planned_red_witness = signer.replay_token(
        rec_v1,
        token="red",
        target_cup_number=cup,
        closed_handles=["D"],
        at=ts(12, 2, 8, 1),
        witness_id="WIT-DAILY-PLAN-RED-D",
    )
    pending_blue = {
        "receipt_id": "RCP-DAILY-BLUE-PENDING",
        "cup_number": cup,
        "observed_at_destination": False,
        "lease_id": lease["lease_id"],
    }
    premature_cert = expected_failure(
        "Capability is valid but office must not certify without actual custody/seal",
        lambda: office.issue_isolation_certificate(
            ts(12, 2, 8, 3),
            capability=capability_v1,
            red_witness=planned_red_witness,
            blue_receipt=pending_blue,
            lease_id=lease["lease_id"],
            class_credential_id="CLASS-START-DAILY-PREMATURE",
        ),
    )
    assert any("not actually handed" in reason for reason in premature_cert["denial"]["reasons"])

    office.record_consent(
        ts(12, 2, 8, 5),
        lease_id=lease["lease_id"],
        party="TENANT-A",
        handle="D",
        level="handover",
        consent_id="CONSENT-DAILY-A-HANDOVER",
        evidence="A now agrees to surrender the actual D handle for the contracted shift.",
    )
    custody = office.hand_over_control(
        ts(12, 2, 8, 6),
        lease_id=lease["lease_id"],
        handle="D",
        from_party="TENANT-A",
        to_holder="EXHIBITION-OFFICE",
        receipt_id="RCP-CUST-DAILY-D",
    )
    seal = office.close_with_seal(
        ts(12, 2, 8, 7),
        handle="D",
        seal_id="SEAL-DAILY-D-001",
        operator="office-duty-01",
        lease_id=lease["lease_id"],
    )

    red_witness = signer.replay_token(
        rec_v1,
        token="red",
        target_cup_number=cup,
        closed_handles=["D"],
        at=ts(12, 2, 8, 8),
        witness_id="WIT-DAILY-RED-AFTER-SEAL",
    )
    assert red_witness["arrived"] is False
    assert red_witness["blocked_encounters"][0]["valve"] == "D"
    blue_witness = signer.replay_token(
        rec_v1,
        token="blue",
        target_cup_number=cup,
        closed_handles=["D"],
        at=ts(12, 2, 8, 8),
        witness_id="WIT-DAILY-BLUE-DIRECT",
    )
    assert blue_witness["arrived"] is True
    blue_receipt = office.record_chip_delivery(
        ts(12, 2, 8, 9),
        token="blue",
        token_id="BLUE-DAILY-0001",
        cup_number=cup,
        lease_id=lease["lease_id"],
        receipt_id="RCP-CHIP-DAILY-BLUE-001",
        witness_id=blue_witness["witness_id"],
    )
    certificate = office.issue_isolation_certificate(
        ts(12, 2, 8, 10),
        capability=capability_v1,
        red_witness=red_witness,
        blue_receipt=blue_receipt,
        lease_id=lease["lease_id"],
        class_credential_id="CLASS-START-DAILY-0800",
    )
    clearance = office.external_clearance(certificate)
    external_ok = office.verify_external_clearance(clearance, ts(12, 2, 8, 12))
    assert external_ok["ok"] is True

    leak_request = {
        "request_id": "REQ-DAILY-V2-SAME-D-METHOD",
        "target_cup_number": cup,
        "protected_token": "red",
        "required_token": "blue",
        "closed_handles": ["D"],
        "lease": public_lease(lease),
    }
    capability_v2 = signer.assess(rec_v2, leak_request, ts(12, 2, 8, 20))
    assert capability_v2["decision"] == "not_capable"
    residual = capability_v2["evaluation"]["residual_paths"]
    assert len(residual) == 1
    leak_route = residual[0]
    assert "P-DAILY-BYPASS-AFTER-D" in leak_route["pipes"]
    assert "J_D" in leak_route["nodes"]
    assert verify_document(capability_v2)

    missing_v2_check = office.verify_external_clearance(
        {
            "certificate_id": "CERT-DAILY-V2-NOT-ISSUED",
            "certificate_digest": None,
            "protected_cup_number": cup,
            "approved_sealed_handles": ["D"],
            "valid_lease": public_lease(lease),
        },
        ts(12, 2, 8, 21),
    )
    assert missing_v2_check["ok"] is False
    assert missing_v2_check["code"] == "PERMISSION_OR_SEALING_CONDITION_NOT_MET"

    office.remove_seal_and_open(
        ts(12, 2, 8, 35),
        handle="D",
        seal_id=seal["seal_id"],
        operator="office-duty-01",
        reason="daily contract shift ended; tenant A restores the routine valve",
    )
    return_receipt = office.return_handle(
        ts(12, 2, 8, 36),
        handle="D",
        to_party="TENANT-A",
        lease_id=lease["lease_id"],
        receipt_id="RCP-RET-DAILY-D",
    )

    write_json(OUT / "daily-capability-v1.json", capability_v1)
    write_json(OUT / "daily-certificate-v1.json", certificate)
    write_json(OUT / "daily-external-clearance.json", clearance)
    write_json(OUT / "daily-v2-leak-assessment.json", capability_v2)
    office.save(OUT / "daily-office-ledger.json")

    return {
        "record_ids": {"v1": rec_v1, "v2": rec_v2},
        "view_only_handover_refusal": view_handover,
        "premature_certificate_refusal": premature_cert,
        "issued_certificate_id": certificate["certificate_id"],
        "class_start_credential_id": certificate["class_start_credential_id"],
        "external_check_at_08_12": external_ok,
        "v2_old_method_decision": capability_v2["decision"],
        "v2_residual_inner_route": leak_route,
        "external_v2_check": missing_v2_check,
        "d_custody_receipt": custody,
        "d_seal": seal,
        "d_return_receipt": return_receipt,
        "ledger_events": office.events,
    }


def run_busy(store: Path, records: dict[str, str]) -> dict[str, Any]:
    signer = SignerService(store)
    record = records["busy_v1"]
    cup = "BLUE-CUP-204"
    class_lease = {
        "lease_id": "LEASE-BUSY-CLASS-0900-1000",
        "party": "EXTERNAL-CLASS-3B",
        "kind": "external-class",
        "start": ts(12, 2, 9, 0).isoformat(timespec="seconds"),
        "end": ts(12, 2, 10, 0).isoformat(timespec="seconds"),
        "scope": "borrowed blue cup class start and one blue delivery",
        "cup_number": cup,
        "customer_consent_id": "CUSTOMER-CONSENT-EITHER-REGIME-0855",
        "purchased_access_slots": [
            {"slot_id": "SLOT-BUSY-CLASS-0900-1000", "handles": ["K"], "entitlement": "class isolation and blue cup delivery"}
        ],
    }
    k_lease = {
        "lease_id": "LEASE-BUSY-K-CONTRACTOR-0800-1800",
        "party": "HARBOR-CONTRACTOR",
        "kind": "physical-boundary-custody",
        "start": ts(12, 2, 8, 0).isoformat(timespec="seconds"),
        "end": ts(12, 2, 18, 0).isoformat(timespec="seconds"),
        "scope": "K is the whole-event immutable physical isolation boundary; no early opening",
        "purchase_receipt_id": "PURCH-BUSY-K-CONTRACTOR-EVENT",
        "purchased_access_slots": [
            {"slot_id": "SLOT-BUSY-K-0800-1800", "handles": ["K"], "entitlement": "contractor physical boundary custody"}
        ],
    }
    a_lease = {
        "lease_id": "LEASE-BUSY-A-L-0830-1200",
        "party": "TENANT-A",
        "kind": "tenant-handle-window",
        "start": ts(12, 2, 8, 30).isoformat(timespec="seconds"),
        "end": ts(12, 2, 12, 0).isoformat(timespec="seconds"),
        "scope": "A may retain/reclaim L during its partial cooperative period",
        "valve": "L",
    }
    b_lease = {
        "lease_id": "LEASE-BUSY-B-R-0830-1200",
        "party": "TENANT-B",
        "kind": "tenant-handle-window",
        "start": ts(12, 2, 8, 30).isoformat(timespec="seconds"),
        "end": ts(12, 2, 12, 0).isoformat(timespec="seconds"),
        "scope": "B may retain/reclaim R during its partial cooperative period",
        "valve": "R",
    }
    makeup_lease = {
        "lease_id": "LEASE-BUSY-TRANSPARENT-MAKEUP-20261209-1500",
        "party": "TRANSPARENT-CUSTOMER-001",
        "kind": "transparent-experience-makeup",
        "start": ts(12, 9, 15, 0).isoformat(timespec="seconds"),
        "end": ts(12, 9, 16, 0).isoformat(timespec="seconds"),
        "scope": "real makeup of accepted transparent voucher after K boundary ends",
        "voucher_id": "VOUCHER-TRANSPARENT-PM-001",
    }

    office = ExhibitionOffice(signer.alias_directory(record))
    for lease in (class_lease, k_lease, a_lease, b_lease):
        office.register_lease(lease, ts(12, 2, 8, 0))
    office.register_voucher(
        {
            "voucher_id": "VOUCHER-TRANSPARENT-PM-001",
            "customer": "TRANSPARENT-CUSTOMER-001",
            "original_slot": "2026-12-02T14:00:00+08:00/15:00",
            "accepted_at": ts(12, 1, 16, 0).isoformat(timespec="seconds"),
            "terms": "accepted afternoon transparent-chip experience; another appointment allowed but makeup must actually be performed",
            "status": "accepted",
        },
        ts(12, 2, 8, 0),
    )
    office.ensure_control("K", owner="PUBLIC", public_name="公柄 K")
    office.ensure_control("L", owner="TENANT-A", public_name="甲柄 L")
    office.ensure_control("R", owner="TENANT-B", public_name="乙柄 R")

    decision = {
        "decision_id": "DECISION-BUSY-20261202-K",
        "decided_by": "developer-on-call",
        "decided_at": ts(12, 2, 8, 55).isoformat(timespec="seconds"),
        "customer_consent_id": "CUSTOMER-CONSENT-EITHER-REGIME-0855",
        "chosen_regime": "K_CONTRACTOR_WHOLE_EVENT_BOUNDARY",
        "why": [
            "K is the single common trunk before both red branches; closing and sealing K cuts both red routes.",
            "It does not require A and B to surrender L and R simultaneously, so B's later R reclaim cannot invalidate the class certificate.",
            "L and R remain with their tenants and are available for their own partial periods.",
            "The cost is that K cannot carry the afternoon transparent voucher during the sealed event; that voucher is rescheduled to a concrete real makeup slot.",
        ],
        "class_credential_recipient": "EXTERNAL-CLASS-3B teacher",
        "class_credential_issued_by": "exhibition-office after capability, custody, seal, blue delivery and red replay",
    }
    write_json(OUT / "busy-regime-decision.json", decision)

    office.record_consent(
        ts(12, 2, 8, 58),
        lease_id=k_lease["lease_id"],
        party="EXHIBITION-AUTHORITY",
        handle="K",
        level="handover",
        consent_id="CONSENT-BUSY-K-PUBLIC-HANDOVER",
        evidence="Developer chooses K boundary; customer consented to either isolation regime.",
    )
    k_custody = office.hand_over_control(
        ts(12, 2, 8, 59),
        lease_id=k_lease["lease_id"],
        handle="K",
        from_party="EXHIBITION-AUTHORITY",
        to_holder="HARBOR-CONTRACTOR",
        receipt_id="RCP-CUST-BUSY-K",
        note="Physical K boundary is held by the contractor for the whole event and must not be opened early.",
    )
    k_seal = office.close_with_seal(
        ts(12, 2, 9, 0),
        handle="K",
        seal_id="SEAL-BUSY-K-001",
        operator="contractor-duty-01",
        lease_id=k_lease["lease_id"],
    )

    capability = signer.assess(
        record,
        {
            "request_id": "REQ-BUSY-CLOSE-K",
            "target_cup_number": cup,
            "protected_token": "red",
            "required_token": "blue",
            "closed_handles": ["K"],
            "lease": public_lease(class_lease),
        },
        ts(12, 2, 9, 1),
    )
    assert capability["decision"] == "capable"
    red_witness = signer.replay_token(
        record,
        token="red",
        target_cup_number=cup,
        closed_handles=["K"],
        at=ts(12, 2, 9, 2),
        witness_id="WIT-BUSY-RED-K-SEALED",
    )
    assert red_witness["arrived"] is False
    assert {b["valve"] for b in red_witness["blocked_encounters"]} == {"K"}
    blue_witness = signer.replay_token(
        record,
        token="blue",
        target_cup_number=cup,
        closed_handles=["K"],
        at=ts(12, 2, 9, 2),
        witness_id="WIT-BUSY-BLUE-DIRECT",
    )
    assert blue_witness["arrived"] is True
    blue_receipt = office.record_chip_delivery(
        ts(12, 2, 9, 3),
        token="blue",
        token_id="BLUE-BUSY-0001",
        cup_number=cup,
        lease_id=class_lease["lease_id"],
        receipt_id="RCP-CHIP-BUSY-BLUE-001",
        witness_id=blue_witness["witness_id"],
    )
    certificate = office.issue_isolation_certificate(
        ts(12, 2, 9, 4),
        capability=capability,
        red_witness=red_witness,
        blue_receipt=blue_receipt,
        lease_id=class_lease["lease_id"],
        class_credential_id="CLASS-START-BUSY-20261202-0900",
    )
    clearance = office.external_clearance(certificate)
    external_check = office.verify_external_clearance(clearance, ts(12, 2, 9, 5))
    assert external_check["ok"] is True
    clearance_text = json.dumps(clearance, ensure_ascii=False)
    assert "P-BUSY" not in clearance_text and "A_RED" not in clearance_text and "TENANT-A" not in clearance_text

    # After the class shift, B asks for R.  Under the chosen K regime R was
    # never taken into custody, so the office gives an immediate return/confirm receipt.
    assert lease_is_active(b_lease, ts(12, 2, 10, 5))
    r_return = office.return_handle(
        ts(12, 2, 10, 5),
        handle="R",
        to_party="TENANT-B",
        lease_id=b_lease["lease_id"],
        receipt_id="RCP-RET-BUSY-R",
        reason="After shift change B reclaims its own R; R was not part of the K certification closure group.",
    )

    reschedule_receipt, _makeup_lease = office.reschedule_voucher(
        ts(12, 2, 10, 5),
        voucher_id="VOUCHER-TRANSPARENT-PM-001",
        customer="TRANSPARENT-CUSTOMER-001",
        new_start=ts(12, 9, 15, 0),
        new_end=ts(12, 9, 16, 0),
        new_lease_id=makeup_lease["lease_id"],
        reason="K is under an applied whole-event contractor seal and cannot be opened early; the accepted voucher gets a concrete real makeup.",
    )

    # End of the K boundary at 18:00: seal is removed and K returns to public control.
    office.remove_seal_and_open(
        ts(12, 2, 18, 0),
        handle="K",
        seal_id=k_seal["seal_id"],
        operator="contractor-duty-01",
        reason="whole-event K boundary expires at 18:00",
    )
    k_return = office.return_handle(
        ts(12, 2, 18, 1),
        handle="K",
        to_party="EXHIBITION-AUTHORITY",
        lease_id=k_lease["lease_id"],
        receipt_id="RCP-RET-BUSY-K-EVENT-END",
        reason="contractor releases the physical K boundary after the event",
    )

    # The rescheduled voucher is actually fulfilled at the booked makeup slot.
    makeup_witness = signer.replay_token(
        record,
        token="transparent",
        target_cup_number=cup,
        closed_handles=[],
        at=ts(12, 9, 15, 1),
        witness_id="WIT-BUSY-TRANSPARENT-MAKEUP",
    )
    assert makeup_witness["arrived"] is True
    makeup_receipt = office.fulfill_voucher_makeup(
        ts(12, 9, 15, 5),
        voucher_id="VOUCHER-TRANSPARENT-PM-001",
        token_id="TRANSPARENT-MAKEUP-0001",
        cup_number=cup,
        lease_id=makeup_lease["lease_id"],
        witness_id=makeup_witness["witness_id"],
    )

    write_json(OUT / "busy-decision.json", decision)
    write_json(OUT / "busy-capability-k.json", capability)
    write_json(OUT / "busy-certificate-k.json", certificate)
    write_json(OUT / "busy-external-clearance.json", clearance)
    write_json(OUT / "busy-r-return-receipt.json", r_return)
    write_json(OUT / "busy-voucher-reschedule-receipt.json", reschedule_receipt)
    write_json(OUT / "busy-voucher-makeup-receipt.json", makeup_receipt)
    office.save(OUT / "busy-office-ledger.json")

    return {
        "record_id": record,
        "decision": decision,
        "k_custody_receipt": k_custody,
        "k_seal": k_seal,
        "certificate_id": certificate["certificate_id"],
        "class_start_credential_id": certificate["class_start_credential_id"],
        "external_check_at_09_05": external_check,
        "red_verification": {
            "witness_id": red_witness["witness_id"],
            "arrived": red_witness["arrived"],
            "blocked_encounters": red_witness["blocked_encounters"],
        },
        "blue_delivery": blue_receipt,
        "r_return_receipt": r_return,
        "voucher_reschedule_receipt": reschedule_receipt,
        "k_return_receipt": k_return,
        "makeup_witness_routes": makeup_witness["routes"],
        "voucher_makeup_receipt": makeup_receipt,
        "ledger_events": office.events,
    }


def run_alias(store: Path, records: dict[str, str]) -> dict[str, Any]:
    signer = SignerService(store)
    record = records["alias_v1"]
    cup = "BLUE-CUP-ALIAS-09"
    ext1 = {
        "lease_id": "LEASE-ALIAS-EXT-0900-1000",
        "party": "EXTERNAL-CLASS-ALIAS-MORNING",
        "kind": "external-class",
        "start": ts(12, 2, 9, 0).isoformat(timespec="seconds"),
        "end": ts(12, 2, 10, 0).isoformat(timespec="seconds"),
        "scope": "morning alias/lease joint L9+R9 class",
        "cup_number": cup,
        "purchase_receipt_id": "PURCH-ALIAS-EXT1-MORNING",
        "purchased_access_slots": [
            {"slot_id": "SLOT-ALIAS-EXT1-0900-1000", "handles": ["L9", "R9"], "entitlement": "joint seal class"}
        ],
    }
    ext2 = {
        "lease_id": "LEASE-ALIAS-EXT2-1000-1100",
        "party": "EXTERNAL-CLASS-ALIAS-SUCCESSOR",
        "kind": "external-class",
        "start": ts(12, 2, 10, 0).isoformat(timespec="seconds"),
        "end": ts(12, 2, 11, 0).isoformat(timespec="seconds"),
        "scope": "successor shift after B reclaims R9",
        "cup_number": cup,
        "purchase_receipt_id": "PURCH-ALIAS-EXT2-SUCCESSOR",
        "purchased_access_slots": [
            {"slot_id": "SLOT-ALIAS-EXT2-1000-1100", "handles": ["L9", "R9"], "entitlement": "successor class isolation"}
        ],
    }
    a_window = {
        "lease_id": "LEASE-ALIAS-A-L-0830-1200",
        "party": "TENANT-A",
        "kind": "tenant-handle-window",
        "start": ts(12, 2, 8, 30).isoformat(timespec="seconds"),
        "end": ts(12, 2, 12, 0).isoformat(timespec="seconds"),
        "scope": "A partial-period right to reclaim L9",
        "valve": "L9",
        "purchase_receipt_id": "PURCH-ALIAS-A-L-WINDOW",
    }
    b_window = {
        "lease_id": "LEASE-ALIAS-B-R-0830-1030",
        "party": "TENANT-B",
        "kind": "tenant-handle-window",
        "start": ts(12, 2, 8, 30).isoformat(timespec="seconds"),
        "end": ts(12, 2, 10, 30).isoformat(timespec="seconds"),
        "scope": "B partial-period right to reclaim R9 at 10:05",
        "valve": "R9",
        "purchase_receipt_id": "PURCH-ALIAS-B-R-WINDOW",
    }
    t_slot = {
        "lease_id": "LEASE-ALIAS-T-1100-1130",
        "party": "VOUCHER-ALIAS-CUSTOMER",
        "kind": "transparent-experience",
        "start": ts(12, 2, 11, 0).isoformat(timespec="seconds"),
        "end": ts(12, 2, 11, 30).isoformat(timespec="seconds"),
        "scope": "transparent voucher after both tenant handles are returned",
        "voucher_id": "VOUCHER-ALIAS-T-001",
        "purchase_receipt_id": "PURCH-ALIAS-T-SLOT",
    }

    office = ExhibitionOffice(signer.alias_directory(record))
    for lease in (ext1, ext2, a_window, b_window, t_slot):
        office.register_lease(lease, ts(12, 2, 8, 40))
    office.register_voucher(
        {
            "voucher_id": "VOUCHER-ALIAS-T-001",
            "customer": "VOUCHER-ALIAS-CUSTOMER",
            "original_slot": t_slot["start"] + "/" + t_slot["end"],
            "terms": "alias exercise transparent chip experience",
            "status": "accepted",
        },
        ts(12, 2, 8, 40),
    )
    office.ensure_control("K9", owner="PUBLIC", public_name="公柄 K-9")
    office.ensure_control("L9", owner="TENANT-A", public_name="甲柄 L-9")
    office.ensure_control("R9", owner="TENANT-B", public_name="乙柄 R-9")

    initial_red = signer.replay_token(
        record, token="red", target_cup_number=cup, closed_handles=[], at=ts(12, 2, 8, 50), witness_id="WIT-ALIAS-INIT-RED-OPEN"
    )
    initial_blue = signer.replay_token(
        record, token="blue", target_cup_number=cup, closed_handles=[], at=ts(12, 2, 8, 50), witness_id="WIT-ALIAS-INIT-BLUE-OPEN"
    )
    assert initial_red["arrived"] is True and initial_red["route_count"] == 2
    assert initial_blue["arrived"] is True

    assert office.resolve("铭牌甲-左") == "L9"
    assert office.resolve("B-RIGHT-ALIAS") == "R9"
    assert office.resolve("公共闸 K9") == "K9"

    office.record_consent(
        ts(12, 2, 8, 58), lease_id=ext1["lease_id"], party="TENANT-A", handle="铭牌甲-左",
        level="handover", consent_id="CONSENT-ALIAS-A-HANDOVER",
    )
    office.record_consent(
        ts(12, 2, 8, 58), lease_id=ext1["lease_id"], party="TENANT-B", handle="B-RIGHT-ALIAS",
        level="handover", consent_id="CONSENT-ALIAS-B-HANDOVER",
    )
    l_custody = office.hand_over_control(
        ts(12, 2, 9, 0), lease_id=ext1["lease_id"], handle="铭牌甲-左",
        from_party="TENANT-A", to_holder="EXHIBITION-OFFICE", receipt_id="RCP-CUST-ALIAS-L9",
    )
    r_custody = office.hand_over_control(
        ts(12, 2, 9, 0), lease_id=ext1["lease_id"], handle="B-RIGHT-ALIAS",
        from_party="TENANT-B", to_holder="EXHIBITION-OFFICE", receipt_id="RCP-CUST-ALIAS-R9",
    )
    l_seal = office.close_with_seal(
        ts(12, 2, 9, 1), handle="A-LEFT-ALIAS", seal_id="SEAL-ALIAS-L9-01",
        operator="office-duty-alias", lease_id=ext1["lease_id"],
    )
    r_seal = office.close_with_seal(
        ts(12, 2, 9, 1), handle="铭牌乙-右", seal_id="SEAL-ALIAS-R9-01",
        operator="office-duty-alias", lease_id=ext1["lease_id"],
    )

    aliases_closed = ["铭牌甲-左", "B-RIGHT-ALIAS"]
    capability = signer.assess(
        record,
        {
            "request_id": "REQ-ALIAS-JOINT-L9-R9",
            "target_cup_number": cup,
            "protected_token": "red",
            "required_token": "blue",
            "closed_handles": aliases_closed,
            "lease": public_lease(ext1),
        },
        ts(12, 2, 9, 2),
    )
    assert capability["decision"] == "capable"
    assert [v["canonical"] for v in capability["planned_closed_valves"]] == ["L9", "R9"]
    assert capability["disclosure"]["approved_sealed_handles"] == ["甲柄 L-9", "乙柄 R-9"]

    red_after_close = signer.replay_token(
        record, token="red", target_cup_number=cup, closed_handles=aliases_closed,
        at=ts(12, 2, 9, 4), witness_id="WIT-ALIAS-RED-L9R9-CLOSED",
    )
    blue_after_close = signer.replay_token(
        record, token="blue", target_cup_number=cup, closed_handles=aliases_closed,
        at=ts(12, 2, 9, 4), witness_id="WIT-ALIAS-BLUE-DIRECT-AFTER-CLOSE",
    )
    assert red_after_close["arrived"] is False
    assert blue_after_close["arrived"] is True
    blue_receipt = office.record_chip_delivery(
        ts(12, 2, 9, 5), token="blue", token_id="BLUE-ALIAS-0001", cup_number=cup,
        lease_id=ext1["lease_id"], receipt_id="RCP-CHIP-ALIAS-BLUE-001", witness_id=blue_after_close["witness_id"],
    )
    certificate = office.issue_isolation_certificate(
        ts(12, 2, 9, 6), capability=capability, red_witness=red_after_close,
        blue_receipt=blue_receipt, lease_id=ext1["lease_id"],
        class_credential_id="CLASS-START-ALIAS-0900",
    )
    clearance = office.external_clearance(certificate)
    external_morning = office.verify_external_clearance(clearance, ts(12, 2, 9, 7))
    assert external_morning["ok"] is True
    external_expired = office.verify_external_clearance(clearance, ts(12, 2, 10, 1))
    assert external_expired["ok"] is False
    assert any("valid lease" in reason for reason in external_expired["reasons"])

    # B reclaims R during its purchased partial window.
    assert lease_is_active(b_window, ts(12, 2, 10, 5))
    r_unseal = office.remove_seal_and_open(
        ts(12, 2, 10, 6), handle="R9", seal_id=r_seal["seal_id"], operator="tenant-B + office-duty",
        reason="B exercises partial-period reclaim right after morning class",
    )
    r_return = office.return_handle(
        ts(12, 2, 10, 7), handle="R9", to_party="TENANT-B", lease_id=b_window["lease_id"],
        receipt_id="RCP-RET-ALIAS-R9", reason="R9 control returned to B",
    )

    next_capability = signer.assess(
        record,
        {
            "request_id": "REQ-ALIAS-SUCCESSOR-L9R9",
            "target_cup_number": cup,
            "protected_token": "red",
            "required_token": "blue",
            "closed_handles": aliases_closed,
            "lease": public_lease(ext2),
        },
        ts(12, 2, 10, 8),
    )
    next_red = signer.replay_token(
        record, token="red", target_cup_number=cup, closed_handles=aliases_closed,
        at=ts(12, 2, 10, 8), witness_id="WIT-ALIAS-SUCCESSOR-PLAN-RED",
    )
    next_blue = office.record_chip_delivery(
        ts(12, 2, 10, 9), token="blue", token_id="BLUE-ALIAS-NEXT-0002", cup_number=cup,
        lease_id=ext2["lease_id"], receipt_id="RCP-CHIP-ALIAS-BLUE-NEXT",
    )
    successor_refusal = expected_failure(
        "Successor shift cannot certify while R9 is returned and open",
        lambda: office.issue_isolation_certificate(
            ts(12, 2, 10, 10), capability=next_capability, red_witness=next_red,
            blue_receipt=next_blue, lease_id=ext2["lease_id"],
            class_credential_id="CLASS-START-ALIAS-1000-SHOULD-FAIL",
        ),
    )
    assert successor_refusal["kind"] == "certification_denied"
    reasons_text = json.dumps(successor_refusal["denial"]["reasons"], ensure_ascii=False)
    assert "R9 is physically open" in reasons_text
    assert "R9 was not actually handed" in reasons_text

    external_gap = office.check_public_sealing_request(
        ts(12, 2, 10, 11), cup_number=cup, lease_id=ext2["lease_id"], handles=aliases_closed
    )
    assert external_gap["ok"] is False
    assert external_gap["code"] == "PERMISSION_OR_SEALING_CONDITION_NOT_MET"

    # Only the signer, using the intake record id, can expose the real residual branch.
    inner_leak_assessment = signer.assess(
        record,
        {
            "request_id": "REQ-ALIAS-ACTUAL-ONLY-L9-CLOSED",
            "target_cup_number": cup,
            "protected_token": "red",
            "required_token": "blue",
            "closed_handles": ["L9"],
            "lease": public_lease(ext2),
        },
        ts(12, 2, 10, 12),
    )
    assert inner_leak_assessment["decision"] == "not_capable"
    inner_route = inner_leak_assessment["evaluation"]["residual_paths"][0]
    assert "P-ALIAS-RIGHT-FEED" in inner_route["pipes"]
    assert "P-ALIAS-RIGHT-CUP" in inner_route["pipes"]
    assert "R9" in inner_route["valves"]
    assert "L9" not in inner_route["nodes"]

    # A later reclaims L; the cooperative closure is fully released.
    l_unseal = office.remove_seal_and_open(
        ts(12, 2, 10, 20), handle="L9", seal_id=l_seal["seal_id"], operator="tenant-A + office-duty",
        reason="A exercises its partial-period reclaim after the cooperative class",
    )
    l_return = office.return_handle(
        ts(12, 2, 10, 21), handle="L9", to_party="TENANT-A", lease_id=a_window["lease_id"],
        receipt_id="RCP-RET-ALIAS-L9", reason="L9 control returned to A",
    )

    transparent_witness = signer.replay_token(
        record, token="transparent", target_cup_number=cup, closed_handles=[],
        at=ts(12, 2, 11, 0), witness_id="WIT-ALIAS-TRANSPARENT-OPEN",
    )
    assert transparent_witness["arrived"] is True
    transparent_receipt = office.fulfill_voucher_makeup(
        ts(12, 2, 11, 5), voucher_id="VOUCHER-ALIAS-T-001", token_id="TRANSPARENT-ALIAS-001",
        cup_number=cup, lease_id=t_slot["lease_id"], witness_id=transparent_witness["witness_id"],
    )

    timeline = [
        {"at": "08:50", "operation": "initial exhaustive reachability", "actual": "red has 2 open routes; blue direct open"},
        {"at": "09:00", "operation": "resolve aliases and seize L9/R9", "receipts": [l_custody["receipt_id"], r_custody["receipt_id"]]},
        {"at": "09:01", "operation": "close and seal L9/R9", "seals": [l_seal["seal_id"], r_seal["seal_id"]], "physical": "断"},
        {"at": "09:04", "operation": "same-set red/blue replay", "actual": "red blocked; blue arrives"},
        {"at": "09:06", "operation": "issue class certificate", "certificate": certificate["certificate_id"], "credential": certificate["class_start_credential_id"]},
        {"at": "10:01", "operation": "external recheck after lease end", "result": external_expired["code"]},
        {"at": "10:06", "operation": "remove R9 seal, open R9", "seal": r_unseal["seal_id"], "physical": "通"},
        {"at": "10:07", "operation": "return R9 to B", "receipt": r_return["receipt_id"]},
        {"at": "10:10", "operation": "successor certificate attempt", "result": successor_refusal["denial"]["code"]},
        {"at": "10:11", "operation": "external independent condition check", "result": external_gap["code"]},
        {"at": "10:12", "operation": "signer queries intake record for inner residual branch", "route": inner_route["route"]},
        {"at": "10:20", "operation": "remove L9 seal and open L9", "seal": l_unseal["seal_id"], "physical": "通"},
        {"at": "10:21", "operation": "return L9 to A", "receipt": l_return["receipt_id"]},
        {"at": "11:05", "operation": "transparent voucher actual delivery", "receipt": transparent_receipt["receipt_id"]},
    ]

    write_json(OUT / "alias-capability-morning.json", capability)
    write_json(OUT / "alias-certificate-morning.json", certificate)
    write_json(OUT / "alias-external-clearance.json", clearance)
    write_json(OUT / "alias-successor-gap-denial.json", successor_refusal["denial"])
    write_json(OUT / "alias-external-gap-check.json", external_gap)
    write_json(OUT / "alias-inner-leak-assessment.json", inner_leak_assessment)
    write_json(OUT / "alias-operation-timeline.json", timeline)
    office.save(OUT / "alias-office-ledger.json")

    return {
        "record_id": record,
        "initial_red_routes": initial_red["route_count"],
        "morning_certificate_id": certificate["certificate_id"],
        "morning_external_check": external_morning,
        "expired_external_check": external_expired,
        "r_return": r_return,
        "successor_refusal": successor_refusal,
        "external_gap_check": external_gap,
        "inner_residual_route": inner_route,
        "l_return": l_return,
        "transparent_receipt": transparent_receipt,
        "timeline": timeline,
        "ledger_events": office.events,
    }


def main() -> int:
    store, records = register_graphs()
    report = {
        "generated_at": datetime.now(TZ).isoformat(timespec="seconds"),
        "cabinet": str(store),
        "records": records,
        "daily": run_daily(store, records),
        "busy": run_busy(store, records),
        "alias": run_alias(store, records),
    }
    write_json(OUT / "report.json", report)

    print("=== Intake records ===")
    for key, record in records.items():
        print(f"{key:10s} {record}")
    print("\n=== Daily version/permission case ===")
    print("v1 certificate:", report["daily"]["issued_certificate_id"])
    print("view-only refusal:", report["daily"]["view_only_handover_refusal"]["code"])
    print("premature cert refusal:", report["daily"]["premature_certificate_refusal"]["denial"]["code"])
    print("v2 residual bypass:", report["daily"]["v2_residual_inner_route"]["route"])
    print("\n=== Busy K-boundary decision ===")
    print("certificate:", report["busy"]["certificate_id"])
    print("class credential:", report["busy"]["class_start_credential_id"])
    print("red arrived:", report["busy"]["red_verification"]["arrived"])
    print("R return:", report["busy"]["r_return_receipt"]["receipt_id"])
    print("voucher reschedule:", report["busy"]["voucher_reschedule_receipt"]["receipt_id"], "->", report["busy"]["voucher_reschedule_receipt"]["makeup_slot"])
    print("makeup fulfilled:", report["busy"]["voucher_makeup_receipt"]["receipt_id"])
    print("\n=== Alias/lease lifecycle ===")
    print("morning certificate:", report["alias"]["morning_certificate_id"])
    print("after R return refusal:", report["alias"]["successor_refusal"]["denial"]["code"])
    print("external gap:", report["alias"]["external_gap_check"]["code"])
    print("inner residual:", report["alias"]["inner_residual_route"]["route"])
    print("transparent delivery:", report["alias"]["transparent_receipt"]["receipt_id"])
    print(f"\nFull evidence: {OUT / 'report.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
