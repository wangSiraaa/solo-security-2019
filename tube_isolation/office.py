"""Exhibition-office custody, lease, seal and certificate ledger.

The office never trusts a graph plan alone.  A certificate is issued only when
the capability is bound to a warehouse record, the red replay uses exactly the
same canonical valve set, one blue delivery was observed in the contract
shift, and every planned handle has an actual handover receipt, applied seal
and closed physical state during a valid lease.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from .model import digest
from .signer import verify_document


def iso(at: datetime) -> str:
    return at.isoformat(timespec="seconds")


def parse_time(value: datetime | str) -> datetime:
    if isinstance(value, datetime):
        return value
    return datetime.fromisoformat(value)


def lease_is_active(lease: dict[str, Any], at: datetime) -> bool:
    return parse_time(lease["start"]) <= at <= parse_time(lease["end"])


class OfficeError(RuntimeError):
    """Base class for exhibition-office workflow failures."""


class ControlHandoverError(OfficeError):
    def __init__(self, message: str, code: str, reasons: list[str]):
        super().__init__(message)
        self.code = code
        self.reasons = reasons


class CertificationDenied(OfficeError):
    def __init__(self, denial: dict[str, Any]):
        self.denial = denial
        super().__init__(f"certificate refused: {denial['code']}")


class ExhibitionOffice:
    def __init__(self, alias_map: dict[str, str] | None = None):
        self.alias_map: dict[str, str] = dict(alias_map or {})
        self.leases: dict[str, dict[str, Any]] = {}
        self.vouchers: dict[str, dict[str, Any]] = {}
        self.consents: list[dict[str, Any]] = []
        self.controls: dict[str, dict[str, Any]] = {}
        self.seals: dict[str, dict[str, Any]] = {}
        self.receipts: dict[str, dict[str, Any]] = {}
        self.certificates: dict[str, dict[str, Any]] = {}
        self.denials: dict[str, dict[str, Any]] = {}
        self.events: list[dict[str, Any]] = []

    def resolve(self, handle: str) -> str:
        return self.alias_map.get(handle, handle)

    def register_alias_map(self, alias_map: dict[str, str]) -> None:
        self.alias_map.update(alias_map)

    def _event(self, kind: str, at: datetime, **payload: Any) -> dict[str, Any]:
        event = {"seq": len(self.events) + 1, "at": iso(at), "kind": kind, **payload}
        self.events.append(event)
        return event

    def register_lease(self, lease: dict[str, Any], at: datetime | None = None) -> dict[str, Any]:
        lease_id = lease["lease_id"]
        if lease_id in self.leases:
            raise OfficeError(f"duplicate lease: {lease_id}")
        required = {"lease_id", "party", "start", "end", "scope"}
        missing = required - lease.keys()
        if missing:
            raise OfficeError(f"lease {lease_id} missing {sorted(missing)}")
        self.leases[lease_id] = dict(lease)
        self._event("lease_registered", at or parse_time(lease["start"]), lease_id=lease_id, scope=lease["scope"])
        return self.leases[lease_id]

    def register_voucher(self, voucher: dict[str, Any], at: datetime) -> dict[str, Any]:
        voucher_id = voucher["voucher_id"]
        if voucher_id in self.vouchers:
            raise OfficeError(f"duplicate voucher: {voucher_id}")
        voucher = dict(voucher)
        voucher.setdefault("status", "accepted")
        self.vouchers[voucher_id] = voucher
        self._event("voucher_registered", at, voucher_id=voucher_id, status=voucher["status"])
        return voucher

    def ensure_control(self, valve: str, owner: str, public_name: str | None = None) -> dict[str, Any]:
        canonical = self.resolve(valve)
        if canonical not in self.controls:
            self.controls[canonical] = {
                "valve": canonical,
                "public_name": public_name or canonical,
                "owner": owner,
                "open": True,
                "custody_holder": owner,
                "custody_receipt_id": None,
                "return_receipt_id": None,
                "seal_id": None,
            }
        return self.controls[canonical]

    def register_valve_roster(self, valves: list[dict[str, Any]]) -> None:
        for valve in valves:
            self.ensure_control(
                valve["canonical"] if "canonical" in valve else valve["id"],
                owner=valve.get("owner", "UNKNOWN"),
                public_name=valve.get("public_name") or valve.get("name"),
            )

    def record_consent(
        self,
        at: datetime,
        *,
        lease_id: str,
        party: str,
        handle: str,
        level: str,
        consent_id: str | None = None,
        evidence: str | None = None,
    ) -> dict[str, Any]:
        if level not in {"view_only", "handover"}:
            raise OfficeError("consent level must be view_only or handover")
        valve = self.resolve(handle)
        record = {
            "consent_id": consent_id or f"CONSENT-{len(self.consents) + 1:04d}",
            "at": iso(at),
            "lease_id": lease_id,
            "party": party,
            "handle_reference": handle,
            "valve": valve,
            "level": level,
            "evidence": evidence,
        }
        self.consents.append(record)
        self._event("consent_recorded", at, **{k: record[k] for k in ("consent_id", "party", "valve", "level", "lease_id")})
        return record

    def _handover_consent(self, valve: str, party: str) -> dict[str, Any] | None:
        for consent in reversed(self.consents):
            if consent["valve"] == valve and consent["party"] == party and consent["level"] == "handover":
                return consent
        return None

    def hand_over_control(
        self,
        at: datetime,
        *,
        lease_id: str,
        handle: str,
        from_party: str,
        to_holder: str,
        receipt_id: str | None = None,
        note: str | None = None,
    ) -> dict[str, Any]:
        valve = self.resolve(handle)
        control = self.ensure_control(valve, owner=from_party)
        if lease_id not in self.leases:
            raise ControlHandoverError("unknown lease", "LEASE_NOT_REGISTERED", [lease_id])
        if not lease_is_active(self.leases[lease_id], at):
            raise ControlHandoverError("handover outside lease", "LEASE_OUT_OF_SCOPE", [lease_id])

        consent = self._handover_consent(valve, from_party)
        if consent is None:
            view_only = [
                c for c in self.consents
                if c["valve"] == valve and c["party"] == from_party and c["level"] == "view_only"
            ]
            if view_only:
                code = "VIEW_ONLY_CONSENT_CANNOT_TRANSFER_CONTROL"
                reasons = [f"{from_party} signed permission to inspect {valve}, but did not hand over the handle"]
            else:
                code = "NO_HANDOVER_CONSENT"
                reasons = [f"no handover consent for {from_party} on {valve}"]
            denial = self.record_denial(at, code=code, reasons=reasons, context={"handle": valve, "lease_id": lease_id})
            raise ControlHandoverError(reasons[0], code, reasons) from None

        if control["custody_holder"] not in {from_party, control["owner"]}:
            raise ControlHandoverError(
                "handle is already held by another custodian",
                "CONTROL_ALREADY_CUSTODIED",
                [f"{valve} held by {control['custody_holder']}"],
            )

        receipt_id = receipt_id or f"RCP-CUST-{len(self.receipts) + 1:04d}"
        receipt = {
            "receipt_id": receipt_id,
            "document_type": "control-custody-receipt/v1",
            "at": iso(at),
            "valve": valve,
            "public_name": control["public_name"],
            "from_party": from_party,
            "to_holder": to_holder,
            "lease_id": lease_id,
            "consent_id": consent["consent_id"],
            "action": "actual_handle_control_taken",
            "note": note,
            "returnable": True,
        }
        self.receipts[receipt_id] = receipt
        control["custody_holder"] = to_holder
        control["custody_receipt_id"] = receipt_id
        self._event(
            "control_handed_over",
            at,
            receipt_id=receipt_id,
            valve=valve,
            from_party=from_party,
            to_holder=to_holder,
            lease_id=lease_id,
        )
        return receipt

    def close_with_seal(
        self,
        at: datetime,
        *,
        handle: str,
        seal_id: str,
        operator: str,
        lease_id: str | None = None,
    ) -> dict[str, Any]:
        valve = self.resolve(handle)
        control = self.controls.get(valve)
        if control is None:
            raise OfficeError(f"no control ledger for {valve}")
        if control["custody_holder"] == control["owner"] or not control.get("custody_receipt_id"):
            raise OfficeError(f"{valve} cannot be sealed by the office before actual control is taken")
        if seal_id in self.seals:
            raise OfficeError(f"seal id already used: {seal_id}")
        if not control["open"]:
            raise OfficeError(f"{valve} is already closed")

        seal = {
            "seal_id": seal_id,
            "document_type": "physical-seal-record/v1",
            "valve": valve,
            "public_name": control["public_name"],
            "status": "applied",
            "applied_at": iso(at),
            "applied_by": operator,
            "lease_id": lease_id,
            "closed_position_observed": True,
        }
        self.seals[seal_id] = seal
        control["open"] = False
        control["seal_id"] = seal_id
        self._event("valve_closed_with_seal", at, seal_id=seal_id, valve=valve, operator=operator)
        return seal

    def remove_seal_and_open(
        self,
        at: datetime,
        *,
        handle: str,
        seal_id: str,
        operator: str,
        reason: str,
    ) -> dict[str, Any]:
        valve = self.resolve(handle)
        control = self.controls[valve]
        seal = self.seals.get(seal_id)
        if seal is None or seal["valve"] != valve:
            raise OfficeError(f"unknown seal for {valve}: {seal_id}")
        if seal["status"] != "applied" or control.get("seal_id") != seal_id:
            raise OfficeError(f"seal {seal_id} is not the active seal on {valve}")
        seal["status"] = "removed"
        seal["removed_at"] = iso(at)
        seal["removed_by"] = operator
        seal["removal_reason"] = reason
        control["open"] = True
        control["seal_id"] = None
        self._event("seal_removed_and_valve_opened", at, seal_id=seal_id, valve=valve, operator=operator, reason=reason)
        return seal

    def return_handle(
        self,
        at: datetime,
        *,
        handle: str,
        to_party: str | None = None,
        lease_id: str | None = None,
        receipt_id: str | None = None,
        reason: str = "tenant reclaims permitted handle window",
    ) -> dict[str, Any]:
        valve = self.resolve(handle)
        control = self.controls[valve]
        if control.get("seal_id"):
            raise OfficeError(f"cannot return sealed {valve}; remove its seal and open it first")
        to_party = to_party or control["owner"]
        prior_holder = control["custody_holder"]
        was_custodied = prior_holder != control["owner"]
        receipt_id = receipt_id or f"RCP-RET-{len(self.receipts) + 1:04d}"
        receipt = {
            "receipt_id": receipt_id,
            "document_type": "control-return-receipt/v1",
            "at": iso(at),
            "valve": valve,
            "public_name": control["public_name"],
            "from_holder": prior_holder,
            "to_party": to_party,
            "lease_id": lease_id,
            "was_custodied": was_custodied,
            "action": "control_returned_to_owner" if was_custodied else "control_confirmed_remaining_with_owner",
            "reason": reason,
            "fulfillable": True,
        }
        self.receipts[receipt_id] = receipt
        control["custody_holder"] = control["owner"]
        control["return_receipt_id"] = receipt_id
        self._event("control_returned", at, receipt_id=receipt_id, valve=valve, to_party=to_party, was_custodied=was_custodied)
        return receipt

    def record_chip_delivery(
        self,
        at: datetime,
        *,
        token: str,
        token_id: str,
        cup_number: str,
        lease_id: str,
        observed: bool = True,
        receipt_id: str | None = None,
        witness_id: str | None = None,
        destination: str | None = None,
    ) -> dict[str, Any]:
        receipt_id = receipt_id or f"RCP-CHIP-{len(self.receipts) + 1:04d}"
        receipt = {
            "receipt_id": receipt_id,
            "document_type": "chip-delivery-receipt/v1",
            "at": iso(at),
            "token": token,
            "token_id": token_id,
            "destination": destination or cup_number,
            "cup_number": cup_number,
            "lease_id": lease_id,
            "observed_at_destination": observed,
            "witness_id": witness_id,
            "fulfillable": True,
        }
        self.receipts[receipt_id] = receipt
        self._event("chip_delivered", at, receipt_id=receipt_id, token=token, token_id=token_id, cup_number=cup_number, lease_id=lease_id)
        return receipt

    def reschedule_voucher(
        self,
        at: datetime,
        *,
        voucher_id: str,
        customer: str,
        new_start: datetime,
        new_end: datetime,
        new_lease_id: str,
        reason: str,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        voucher = self.vouchers.get(voucher_id)
        if voucher is None:
            raise OfficeError(f"unknown voucher: {voucher_id}")
        voucher["status"] = "rescheduled_makeup_booked"
        voucher["makeup_start"] = iso(new_start)
        voucher["makeup_end"] = iso(new_end)
        voucher["makeup_lease_id"] = new_lease_id
        lease = self.register_lease(
            {
                "lease_id": new_lease_id,
                "party": customer,
                "kind": "transparent-experience-makeup",
                "start": iso(new_start),
                "end": iso(new_end),
                "scope": "actual transparent-chip makeup through the preserved K route",
                "voucher_id": voucher_id,
            },
            at=at,
        )
        receipt_id = f"RCP-RESCHED-{voucher_id}"
        receipt = {
            "receipt_id": receipt_id,
            "document_type": "voucher-reschedule-receipt/v1",
            "at": iso(at),
            "voucher_id": voucher_id,
            "customer": customer,
            "original_slot": voucher.get("original_slot"),
            "makeup_slot": {"start": iso(new_start), "end": iso(new_end)},
            "makeup_lease_id": new_lease_id,
            "reason": reason,
            "redemption_code": "MAKEUP-" + digest({"voucher": voucher_id, "slot": iso(new_start)})[:16].upper(),
            "status": "booked_for_real_makeup",
            "fulfillable": True,
        }
        self.receipts[receipt_id] = receipt
        self._event("voucher_rescheduled", at, receipt_id=receipt_id, voucher_id=voucher_id, makeup_lease_id=new_lease_id)
        return receipt, lease

    def fulfill_voucher_makeup(
        self,
        at: datetime,
        *,
        voucher_id: str,
        token_id: str,
        cup_number: str,
        lease_id: str,
        witness_id: str,
    ) -> dict[str, Any]:
        voucher = self.vouchers[voucher_id]
        receipt = self.record_chip_delivery(
            at,
            token="transparent",
            token_id=token_id,
            cup_number=cup_number,
            lease_id=lease_id,
            witness_id=witness_id,
            destination="TRANSPARENT-EXPERIENCE-PORT",
            receipt_id=f"RCP-MAKEUP-FULFILLED-{voucher_id}",
        )
        voucher["status"] = "fulfilled"
        voucher["fulfillment_receipt_id"] = receipt["receipt_id"]
        self._event("voucher_makeup_fulfilled", at, voucher_id=voucher_id, receipt_id=receipt["receipt_id"])
        return receipt

    def record_denial(
        self,
        at: datetime,
        *,
        code: str,
        reasons: list[str],
        context: dict[str, Any] | None = None,
        receipt_id: str | None = None,
    ) -> dict[str, Any]:
        denial_id = receipt_id or f"DENY-{len(self.denials) + 1:04d}"
        denial = {
            "document_type": "office-denial-notice/v1",
            "denial_id": denial_id,
            "at": iso(at),
            "code": code,
            "reasons": reasons,
            "context": context or {},
            "actionable_next_steps": [
                "obtain the missing handover consent and actual custody receipt",
                "apply the matching physical seal and close the canonical valve set",
                "or register and assess a different graph-valid closure under a valid lease",
            ],
            "fulfillable_receipt": True,
        }
        self.denials[denial_id] = denial
        self._event("certificate_or_control_refused", at, denial_id=denial_id, code=code, reasons=reasons)
        return denial

    def issue_isolation_certificate(
        self,
        at: datetime,
        *,
        capability: dict[str, Any],
        red_witness: dict[str, Any],
        blue_receipt: dict[str, Any],
        lease_id: str,
        class_credential_id: str | None = None,
    ) -> dict[str, Any]:
        reasons: list[str] = []

        if not verify_document(capability):
            reasons.append("capability digest verification failed")
        if capability.get("decision") != "capable":
            reasons.append("capability is not a valid isolation capability for the registered graph version")

        intake_record = capability.get("intake", {}).get("record_id")
        if not verify_document(red_witness):
            reasons.append("red replay witness digest verification failed")
        if red_witness.get("record_id") != intake_record:
            reasons.append("red replay was not run against the capability's intake record")

        planned = capability.get("planned_closed_valves", [])
        planned_canonical = [item["canonical"] for item in planned]
        witness_closed = list(red_witness.get("closed_valves", []))
        if sorted(planned_canonical) != sorted(witness_closed):
            reasons.append(
                "closure sets differ: capability="
                f"{sorted(planned_canonical)} red_witness={sorted(witness_closed)}"
            )
        if red_witness.get("arrived") is not False or red_witness.get("route_count", 0) != 0:
            reasons.append("red-token replay still reports a route to the cup")

        lease = self.leases.get(lease_id)
        if lease is None:
            reasons.append(f"contract lease not registered: {lease_id}")
        elif not lease_is_active(lease, at):
            reasons.append(f"certification time {iso(at)} is outside lease {lease_id}")

        target_cup = capability.get("target", {}).get("cup_number")
        if not blue_receipt or blue_receipt.get("cup_number") != target_cup:
            reasons.append("blue delivery receipt does not name the protected cup")
        if not blue_receipt.get("observed_at_destination"):
            reasons.append("one blue chip was not observed at the cup")
        if blue_receipt.get("lease_id") != lease_id:
            reasons.append("blue delivery was not recorded under the contract shift lease")

        closure_group: list[dict[str, Any]] = []
        for item in planned:
            valve = item["canonical"]
            control = self.controls.get(valve)
            if control is None:
                reasons.append(f"no physical control ledger for valve {valve}")
                continue
            seal_id = control.get("seal_id")
            seal = self.seals.get(seal_id) if seal_id else None
            custody_receipt = self.receipts.get(control.get("custody_receipt_id") or "")
            custody_lease = self.leases.get(custody_receipt["lease_id"]) if custody_receipt else None

            if control.get("open", True):
                reasons.append(f"valve {valve} is physically open")
            if not seal_id or seal is None or seal.get("status") != "applied":
                reasons.append(f"valve {valve} has no actually applied matching seal")
            if control.get("custody_holder") == control.get("owner") or not control.get("custody_receipt_id"):
                reasons.append(f"control {valve} was not actually handed over and held by the authorized custodian")
            if custody_lease is not None and not lease_is_active(custody_lease, at):
                reasons.append(f"custody lease for {valve} is not active at certification time")

            closure_group.append(
                {
                    "canonical": valve,
                    "approved_handle": item.get("public_name"),
                    "owner": item.get("owner"),
                    "physical_state": "closed",
                    "seal_id": seal_id,
                    "seal_status": seal["status"] if seal else None,
                    "custody_holder": control.get("custody_holder"),
                    "custody_receipt_id": control.get("custody_receipt_id"),
                }
            )

        if reasons:
            denial = self.record_denial(
                at,
                code="ISOLATION_CERTIFICATE_REFUSED",
                reasons=reasons,
                context={
                    "capability_id": capability.get("assessment_id"),
                    "intake_record_id": intake_record,
                    "lease_id": lease_id,
                    "planned_closed_valves": planned_canonical,
                },
            )
            raise CertificationDenied(denial)

        certificate_id = f"CERT-{digest({'capability': capability['assessment_id'], 'at': iso(at), 'lease': lease_id})[:18].upper()}"
        credential_id = class_credential_id or f"CLASS-START-{certificate_id[5:]}"
        certificate = {
            "document_type": "tube.isolation-certificate/v1",
            "certificate_id": certificate_id,
            "class_start_credential_id": credential_id,
            "issued_by": "exhibition-office",
            "issued_at": iso(at),
            "capability_id": capability["assessment_id"],
            "capability_digest": capability["digest"],
            "intake_record_id": intake_record,
            "logical_name": capability["intake"]["name"],
            "revision": capability["intake"]["revision"],
            "protected_cup": capability["target"],
            "lease_id": lease_id,
            "valid_from": lease["start"],
            "valid_to": lease["end"],
            "closure_group": closure_group,
            "red_verification": {
                "witness_id": red_witness["witness_id"],
                "witness_digest": red_witness["digest"],
                "closed_valves": red_witness["closed_valves"],
                "arrived": False,
                "route_count": 0,
                "blocked_encounters": red_witness["blocked_encounters"],
            },
            "blue_delivery": {
                "receipt_id": blue_receipt["receipt_id"],
                "token_id": blue_receipt["token_id"],
                "at": blue_receipt["at"],
                "observed_at_cup": True,
            },
            "status": "issued",
        }
        from .signer import seal_document

        seal_document(certificate)
        self.certificates[certificate_id] = certificate
        self._event(
            "isolation_certificate_issued",
            at,
            certificate_id=certificate_id,
            class_start_credential_id=credential_id,
            lease_id=lease_id,
            valves=planned_canonical,
        )
        return certificate

    def external_clearance(self, certificate: dict[str, Any]) -> dict[str, Any]:
        return {
            "document_type": "tube.external-clearance/v1",
            "class_start_credential_id": certificate["class_start_credential_id"],
            "certificate_id": certificate["certificate_id"],
            "certificate_digest": certificate["digest"],
            "protected_cup_number": certificate["protected_cup"]["cup_number"],
            "approved_sealed_handles": [item["approved_handle"] for item in certificate["closure_group"]],
            "valid_lease": {
                "lease_id": certificate["lease_id"],
                "start": certificate["valid_from"],
                "end": certificate["valid_to"],
            },
            "issued_at": certificate["issued_at"],
            "status": "certified",
        }

    def verify_external_clearance(self, brief: dict[str, Any], at: datetime) -> dict[str, Any]:
        reasons: list[str] = []
        certificate = self.certificates.get(brief.get("certificate_id", ""))
        if certificate is None:
            reasons.append("certificate is not registered with the exhibition office")
        else:
            if not verify_document(certificate):
                reasons.append("certificate digest verification failed")
            if brief.get("certificate_digest") != certificate.get("digest"):
                reasons.append("external brief does not match the certified document")
            lease = self.leases.get(certificate["lease_id"])
            if lease is None or not lease_is_active(lease, at):
                reasons.append("valid lease period or class scope is not currently satisfied")
            for item in certificate["closure_group"]:
                control = self.controls[item["canonical"]]
                seal = self.seals.get(control.get("seal_id") or "")
                if control.get("open"):
                    reasons.append(f"approved handle {item['approved_handle']} is open")
                elif seal is None or seal.get("status") != "applied":
                    reasons.append(f"approved seal for {item['approved_handle']} is not applied")
                elif control.get("custody_holder") == control.get("owner"):
                    reasons.append(f"control of {item['approved_handle']} has been returned")

        return {
            "checked_at": iso(at),
            "ok": not reasons,
            "code": "EXTERNAL_CLEARANCE_VALID" if not reasons else "PERMISSION_OR_SEALING_CONDITION_NOT_MET",
            "reasons": reasons,
            "external_view": {
                key: brief.get(key)
                for key in (
                    "class_start_credential_id",
                    "certificate_id",
                    "protected_cup_number",
                    "approved_sealed_handles",
                    "valid_lease",
                    "status",
                )
            },
            "inner_graph_disclosed_to_external": False,
        }

    def check_public_sealing_request(
        self,
        at: datetime,
        *,
        cup_number: str,
        lease_id: str,
        handles: list[str],
    ) -> dict[str, Any]:
        """Independent external check using only public lease/control state."""
        reasons: list[str] = []
        lease = self.leases.get(lease_id)
        if lease is None:
            reasons.append("lease is not registered")
        elif not lease_is_active(lease, at):
            reasons.append("requested time is outside the valid lease")

        resolved = []
        for handle in handles:
            valve = self.resolve(handle)
            resolved.append(valve)
            control = self.controls.get(valve)
            if control is None:
                reasons.append(f"approved handle {handle} has no registered control")
                continue
            if control.get("open"):
                reasons.append(f"approved handle {control.get('public_name', handle)} is not closed")
            seal = self.seals.get(control.get("seal_id") or "")
            if not control.get("seal_id") or seal is None or seal.get("status") != "applied":
                reasons.append(f"approved handle {control.get('public_name', handle)} lacks a closed applied seal")
            if control.get("custody_holder") == control.get("owner") or not control.get("custody_receipt_id"):
                reasons.append(f"approved handle {control.get('public_name', handle)} control was not actually surrendered")

        return {
            "checked_at": iso(at),
            "protected_cup_number": cup_number,
            "lease_id": lease_id,
            "approved_handles": handles,
            "ok": not reasons,
            "code": "PUBLIC_SEALING_CONDITIONS_MET" if not reasons else "PERMISSION_OR_SEALING_CONDITION_NOT_MET",
            "reasons": reasons,
            "inner_route_available_to_external": False,
            "next_authoritative_reader": "signer by intake record id",
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "alias_map": self.alias_map,
            "leases": self.leases,
            "vouchers": self.vouchers,
            "consents": self.consents,
            "controls": self.controls,
            "seals": self.seals,
            "receipts": self.receipts,
            "certificates": self.certificates,
            "denials": self.denials,
            "events": self.events,
        }

    def save(self, path: str | Path) -> None:
        Path(path).write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
