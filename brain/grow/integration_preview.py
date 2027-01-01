"""Typed, in-memory integration seam. Nothing enables it or persists lessons.

Only an explicitly injected probe observes decisions. It receives no context,
model prose, action result, identifiers, or fallback reply.
"""
from .shadow_preview import (
    Choice, Decision, Disposition, Lesson, Snapshot, strict_reply_choice,
)


def snapshot(*, step, steps, daylight, in_study, ready_count, hour):
    for value, low, high in ((steps, 1, 10000), (step, 1, steps),
                             (daylight, 0, 1), (ready_count, 0, 8), (hour, 0, 23)):
        if type(value) is not int or not low <= value <= high:
            raise ValueError("Invalid shadow state")
    if type(in_study) is not bool:
        raise ValueError("Invalid shadow location")
    phase = 0 if step * 3 <= steps else 1 if step * 3 <= steps * 2 else 2
    period = 0 if 5 <= hour < 12 else 1 if 12 <= hour < 17 else 2 if 17 <= hour < 21 else 3
    return Snapshot(phase, 0 if daylight else 1, 0 if in_study else 1,
                    min(ready_count, 2), period)


def classify(reply, *, recognized, in_lane):
    """Routing supplies recognition/lane; the lesson contract stays strict."""
    if (type(reply) is not dict
            or reply.keys() != {"thought", "feeling", "action", "args"}
            or any(type(reply[k]) is not str for k in ("thought", "feeling", "action"))
            or type(reply["args"]) is not dict):
        return Disposition.INVALID
    choice = strict_reply_choice(reply)
    if reply["action"] == "hand_over":
        return Disposition.EXPLICIT_HANDOVER if choice is Choice.HANDOVER else Disposition.INVALID
    if not recognized:
        return Disposition.INVALID
    if not in_lane or reply["action"] not in ("look", "hand_over"):
        return Disposition.OUT_OF_LANE
    return Disposition.DIRECT if choice is not None else Disposition.INVALID


class ShadowProbe:
    """Synthetic harness only; never constructed by Live or a config setting."""
    def __init__(self):
        self.rows = []
        self.dispositions = []

    def boundary(self, before, disposition, *, action=None, args=None):
        token = Decision.from_boundary(before, disposition, action=action, args=args)
        self.dispositions.append(token.disposition)
        return token

    def emit(self, lesson):
        if type(lesson) is not Lesson:
            raise ValueError("Invalid shadow lesson")
        self.rows.append(lesson.row())
