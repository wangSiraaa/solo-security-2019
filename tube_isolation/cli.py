"""Command-line reader for the signer's intake-bound graph assessment."""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import Any

from .signer import SignerService


def parse_at(value: str | None) -> datetime:
    if value:
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None:
            raise argparse.ArgumentTypeError("--at must include a timezone offset")
        return parsed
    return datetime.now().astimezone()


def load_lease(args: argparse.Namespace) -> dict[str, Any] | None:
    if args.lease_json:
        return json.loads(args.lease_json)
    if args.lease_file:
        return json.loads(Path(args.lease_file).read_text(encoding="utf-8"))
    return None


def add_graph_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--store", required=True, help="intake cabinet directory")
    parser.add_argument("--record", required=True, help="content-addressed intake record id")
    parser.add_argument("--cup", required=True, help="protected cup number")
    parser.add_argument("--close", action="append", default=[], help="valve id or nameplate; repeatable")
    parser.add_argument("--at", help="assessment time as ISO-8601 with offset")
    parser.add_argument("--output", help="write JSON document to this path")


def print_document(document: dict[str, Any], output: str | None) -> None:
    text = json.dumps(document, ensure_ascii=False, indent=2) + "\n"
    if output:
        Path(output).write_text(text, encoding="utf-8")
    else:
        print(text, end="")


def command_assess(args: argparse.Namespace) -> int:
    signer = SignerService(args.store)
    request = {
        "target_cup_number": args.cup,
        "protected_token": args.protected_token,
        "required_token": None if args.no_required_token else args.required_token,
        "closed_handles": args.close,
        "lease": load_lease(args),
    }
    document = signer.assess(args.record, request, parse_at(args.at))
    print_document(document, args.output)
    return 0 if document["decision"] == "capable" else 2


def command_replay(args: argparse.Namespace) -> int:
    signer = SignerService(args.store)
    document = signer.replay_token(
        args.record,
        token=args.token,
        target_cup_number=args.cup,
        closed_handles=args.close,
        at=parse_at(args.at),
        witness_id=args.witness_id,
    )
    print_document(document, args.output)
    return 0 if document["arrived"] is False or args.allow_arrival else 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Read registered tube graphs and issue bound assessments")
    sub = parser.add_subparsers(dest="command", required=True)

    assess = sub.add_parser("assess", help="assess a closure set against one intake record")
    add_graph_args(assess)
    assess.add_argument("--protected-token", default="red")
    assess.add_argument("--required-token", default="blue")
    assess.add_argument("--no-required-token", action="store_true")
    assess.add_argument("--lease-json", help="lease object as JSON")
    assess.add_argument("--lease-file", help="lease object JSON file")
    assess.set_defaults(func=command_assess)

    replay = sub.add_parser("replay", help="exhaustively replay one token color")
    add_graph_args(replay)
    replay.add_argument("--token", required=True, help="source token color/name, e.g. red or blue")
    replay.add_argument("--witness-id")
    replay.add_argument("--allow-arrival", action="store_true", help="do not exit nonzero when the token arrives")
    replay.set_defaults(func=command_replay)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
