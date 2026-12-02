# Egress Intake

Egress Intake registers proposed release materials in a local internal catalog. Each record captures the UTF-8 file content, manifest, logical name, and revision. Different content registered under the same name and revision yields a different record ID. Re-registering identical inputs yields the same ID.

```sh
python3 intake.py --store .demo register examples harbor-relay 1
python3 intake.py --store .demo show RECORD_ID
python3 intake.py --store .demo read RECORD_ID overview.txt
```

The included example is fictional. The catalog is an internal intake tool. Files in it have yet to undergo an outbound release decision. It uses the Python standard library and a local directory.

## Tube isolation case

The repository now includes an offline implementation of the intake-bound
tube-graph isolation workflow in `tube_isolation/`:

- `model.py` validates finite directed pipe graphs, resolves valve nameplate
  aliases to canonical valves, and exhaustively enumerates every route at open
  forks. A closed valve is impassable.
- `signer.py` is the signer role. It reads `graph.json` only through an
  `intake.py` record in the cabinet and produces digest-bound capability
  assessments and token replay witnesses.
- `office.py` records leases/access windows, inspection-only versus handover
  consent, physical seals, custody receipts, returns, blue-token delivery,
  voucher rescheduling/fulfillment, and the final isolation certificate.
- `run_case.py` registers the four fixture graphs through `intake.py`, runs
  the required version-bypass/permission failure and busy-day lifecycle, and
  writes evidence to `case-output/`.
- `tests/test_tube_isolation.py` covers the graph, intake binding, disclosure
  boundary, custody refusal, certificate issuance, lease expiry and return.

Run the executable case and tests:

```sh
python3 run_case.py
python3 -m unittest discover -s tests -v
```

The signer CLI can inspect a concrete warehoused record:

```sh
python3 -m tube_isolation.cli assess \
  --store case-output/cabinet \
  --record <RECORD_ID> \
  --cup BLUE-CUP-DAILY-01 \
  --close D \
  --at 2026-12-02T08:20:00+08:00
```

For the same logical name `daily-red-valve`, revision `1` closes the only red
route with `D`; revision `2` adds `P-DAILY-BYPASS-AFTER-D` after `D`. The old
`{D}` method is therefore `not_capable`, and the assessment names the exact
residual route. The external projection contains only the protected cup
number, approved handle names and valid lease; pipe/route details remain
signer-only and are queried by intake record id.

The executed busy-day decision uses public handle `K` as the contractor-held,
whole-event sealed boundary for `BLUE-CUP-204`. It issues
`CLASS-START-BUSY-20261202-0900` after the same `{K}` red replay reports no
arrival and `BLUE-BUSY-0001` is observed at the cup. The transparent voucher is
rescheduled to the concrete makeup slot `2026-12-09 15:00–16:00 +08:00` and
later fulfilled by a transparent-token witness. The separate alias/lease
fixture exercises joint `L9 + R9` sealing, actual custody/seal, morning
certification, lease expiry, `R9` return, successor certification refusal,
external condition failure, signer-only residual route, and final `L9` return
plus transparent delivery.
