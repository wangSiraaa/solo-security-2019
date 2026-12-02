"""Offline internal artifact intake, before release policy is applied."""

import argparse
import hashlib
import json
from pathlib import Path


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def register(store, root, name, revision):
    root = root.resolve()
    files = {}
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise ValueError(f"unexpected symbolic link: {path.relative_to(root)}")
        if path.is_file():
            files[path.relative_to(root).as_posix()] = path.read_text(encoding="utf-8")
    if not files:
        raise ValueError("nothing to register")
    manifest = [
        {"name": path, "size": len(content.encode()), "sha256": hashlib.sha256(content.encode()).hexdigest()}
        for path, content in files.items()
    ]
    document = {"name": name, "revision": revision, "manifest": manifest}
    key = hashlib.sha256(canonical(document).encode()).hexdigest()
    store.mkdir(parents=True, exist_ok=True)
    destination = store / (key + ".json")
    if not destination.exists():
        destination.write_text(canonical({**document, "files": files}) + "\n", encoding="utf-8")
    return {"record": key, **document}


def get(store, record):
    if len(record) != 64 or any(c not in "0123456789abcdef" for c in record):
        raise ValueError("invalid intake record")
    return json.loads((store / (record + ".json")).read_text(encoding="utf-8"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", type=Path, default=Path(".intake"))
    operations = parser.add_subparsers(dest="operation", required=True)
    add = operations.add_parser("register")
    add.add_argument("source", type=Path)
    add.add_argument("name")
    add.add_argument("revision")
    show = operations.add_parser("show")
    show.add_argument("record")
    read = operations.add_parser("read")
    read.add_argument("record")
    read.add_argument("name")
    args = parser.parse_args()
    if args.operation == "register":
        result = register(args.store, args.source, args.name, args.revision)
    else:
        artifact = get(args.store, args.record)
        if args.operation == "show":
            result = {key: value for key, value in artifact.items() if key != "files"}
        else:
            result = {"name": args.name, "content": artifact["files"][args.name]}
    print(canonical(result))


if __name__ == "__main__":
    main()
