"""Validate the candidate and prove that the uploaded and imported releases match."""
import argparse
import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

FILES = ("sprout.gguf", "Modelfile")


def read_marker(path):
    value = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("expected a JSON object")
    return value


def file_digest(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size == 0:
        raise ValueError(f"expected a nonempty regular file: {path.name}")
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def make_marker(candidate_dir, previous_version, run_id, attempt, kernel_version):
    if type(previous_version) is not int or previous_version < 0:
        raise ValueError("invalid previous release version")
    identifiers = {"run_id": run_id, "attempt": attempt, "kernel_version": kernel_version}
    if not all(re.fullmatch(r"[1-9][0-9]*", value) for value in identifiers.values()):
        raise ValueError("incomplete run provenance")
    folder = Path(candidate_dir)
    meta = read_marker(folder / "meta.json")
    score = meta.get("valid")
    if type(score) not in (int, float) or not 0.9 <= score <= 1.0:
        raise ValueError("candidate did not meet the 90% held-out gate")
    # Allowlist provenance: the Git marker does not expose the private Kaggle owner or arbitrary candidate metadata.
    metrics = {key: meta[key] for key in ("lessons", "tested", "same_choice", "epochs", "style")
               if key in meta and type(meta[key]) in (int, float) and 0 <= meta[key] <= 10**9}
    if "input_contract" in meta:
        if meta["input_contract"] != "grow-structured-v1":
            raise ValueError("unsupported model input contract")
        metrics["input_contract"] = "grow-structured-v1"
    return {
        **metrics, "schema": 1, "version": previous_version + 1, "valid": score,
        "adopted": datetime.now(timezone.utc).date().isoformat(),
        **identifiers,
        "sha256": {name: file_digest(folder / name) for name in FILES},
    }


def same_release(expected, candidate):
    return (type(expected.get("schema")) is int and expected["schema"] == 1
            and type(expected.get("version")) is int and expected["version"] > 0
            and all(isinstance(expected.get(key), str) and re.fullmatch(r"[1-9][0-9]*", expected[key])
                    for key in ("run_id", "attempt", "kernel_version"))
            and isinstance(expected.get("sha256"), dict)
            and set(expected["sha256"]) == set(FILES)
            and all(isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value)
                    for value in expected["sha256"].values())
            and json.dumps(expected, sort_keys=True) == json.dumps(candidate, sort_keys=True))


def verify_bundle(expected, directory):
    folder = Path(directory)
    if not same_release(expected, read_marker(folder / "own_brain.json")):
        raise ValueError("model bundle does not match the Git release marker")
    if any(file_digest(folder / name) != expected["sha256"][name] for name in FILES):
        raise ValueError("model bundle checksum mismatch")


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    stamp = sub.add_parser("stamp")
    for name in ("directory", "previous_marker", "run_id", "attempt", "kernel_version", "output"):
        stamp.add_argument(name)
    for name in ("compare", "verify"):
        command = sub.add_parser(name)
        command.add_argument("expected")
        command.add_argument("target")
    args = parser.parse_args()
    try:
        if args.command == "stamp":
            previous = Path(args.previous_marker)
            prior = read_marker(previous)["version"] if previous.exists() else 0
            result = make_marker(args.directory, prior, args.run_id, args.attempt, args.kernel_version)
            Path(args.output).write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        elif args.command == "verify":
            verify_bundle(read_marker(args.expected), args.target)
        elif not same_release(read_marker(args.expected), read_marker(args.target)):
            raise ValueError("matching remote release marker is not visible")
    except (OSError, KeyError, ValueError) as exc:
        print(f"Release rejected: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
