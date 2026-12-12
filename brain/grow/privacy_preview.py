"""Offline compiler for structured Grow lessons. Not connected to Live or Kaggle.

Only fixed-vocabulary facts/actions enter the training text. Do not derive these
facts from old transcripts or model summaries. A future recorder must supply
them directly from typed world state and the executed action.
"""
import hashlib
import hmac
import json
import re

MIN_ROWS = 150
MIN_DISTINCT = 40
OPTIONS = {
    "phase": ("early", "middle", "late"),
    "light": ("daylight", "dark"),
    "location": ("study", "elsewhere"),
    "ready": ("none", "timer", "several", "other"),
    "period": ("morning", "afternoon", "evening", "night"),
}
FIELDS = frozenset(("schema", "choice", *OPTIONS))
# Use only arguments and thoughts written here; never copy raw model output.
CHOICES = {
    "look_around": ("I'll look around.", "look", {"around": True}),
    "look_ahead": ("I'll look ahead.", "look", {"direction": "ahead"}),
    "look_left": ("I'll look left.", "look", {"direction": "left"}),
    "look_right": ("I'll look right.", "look", {"direction": "right"}),
    "hand_over": ("I'll leave this to my deeper thinking.", "hand_over", {}),
}
SYSTEM = (
    "I'm Sprout. Given a structured snapshot, choose one everyday action "
    "or hand over to deeper thinking. Return one JSON object with "
    "thought, feeling, action and args."
)


def compile_row(row):
    """Reject unknown shapes and values, including otherwise plausible free text."""
    if type(row) is not dict or row.keys() != FIELDS:
        raise ValueError("Invalid structured lesson fields")
    if type(row["schema"]) is not int or row["schema"] != 1:
        raise ValueError("Invalid structured lesson version")
    for field, choices in OPTIONS.items():
        value = row[field]
        if type(value) is not str or value not in choices:
            raise ValueError("Invalid structured lesson state")
    choice = row["choice"]
    if type(choice) is not str or choice not in CHOICES:
        raise ValueError("Invalid structured lesson action")
    # Render only table-owned strings, not even the original accepted strings.
    facts = {k: values[values.index(row[k])] for k, values in OPTIONS.items()}
    thought, action, args = CHOICES[choice]
    reply = {"thought": thought, "feeling": "calm", "action": action, "args": args}
    return {"messages": [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": json.dumps(facts, sort_keys=True)},
        {"role": "assistant", "content": json.dumps(reply, sort_keys=True)},
    ]}


def compile_dataset(rows):
    """Return bytes only after both current Grow count thresholds are met."""
    examples = [compile_row(row) for row in rows]
    if len(examples) < MIN_ROWS:
        raise ValueError("Not enough eligible structured lessons")
    prompts = {row["messages"][1]["content"] for row in examples}
    if len(prompts) < MIN_DISTINCT:
        raise ValueError("Not enough distinct structured lesson inputs")
    return b"".join((json.dumps(row, sort_keys=True) + "\n").encode() for row in examples)


def verify_payload(payload, expected_digest):
    """Use the exact bytes that passed verification; do not reopen the path.

    In a future workflow the digest must come from the trusted exporter via a
    separate channel, never from a manifest in the mounted dataset.
    """
    if type(expected_digest) is not str or not re.fullmatch(r"[0-9a-f]{64}", expected_digest):
        raise ValueError("Missing or invalid expected lesson digest")
    if not hmac.compare_digest(hashlib.sha256(payload).hexdigest(), expected_digest):
        raise ValueError("Lesson bytes do not match the expected export")
    return payload
