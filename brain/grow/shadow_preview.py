"""Typed shadow tokens and the v1 evaluation contract; imports never collect data.

The optional mind hook is disabled unless a synthetic probe is injected. Tokens
use a classified decision and execution result, never a retained transcript.
"""
from dataclasses import dataclass
from enum import Enum

from .privacy_preview import CHOICES, OPTIONS, compile_row

CONTRACT = "grow-structured-v1"


class Disposition(Enum):
    DIRECT = 1
    EXPLICIT_HANDOVER = 2
    SKIPPED = 3
    INVALID = 4
    OUT_OF_LANE = 5


class Choice(Enum):
    AROUND = "look_around"
    AHEAD = "look_ahead"
    LEFT = "look_left"
    RIGHT = "look_right"
    HANDOVER = "hand_over"


@dataclass(frozen=True, slots=True)
class Snapshot:
    phase: int
    light: int
    location: int
    ready: int
    period: int

    def __post_init__(self):
        for name, table in OPTIONS.items():
            index = getattr(self, name)
            if type(index) is not int or not 0 <= index < len(table):
                raise ValueError("Not a valid typed state index")

    def structured_facts(self):
        return {name: table[getattr(self, name)] for name, table in OPTIONS.items()}


def choice_for(action, args):
    """Match the entire effective action, with no coercion or extra keys."""
    if type(action) is not str or type(args) is not dict:
        return None
    if any(type(k) is not str for k in args):
        return None
    if action == "hand_over" and not args:
        return Choice.HANDOVER
    if action != "look":
        return None
    if args.keys() == {"around"} and args["around"] is True:
        return Choice.AROUND
    if args.keys() == {"direction"} and type(args["direction"]) is str:
        return {
            "ahead": Choice.AHEAD, "left": Choice.LEFT, "right": Choice.RIGHT,
        }.get(args["direction"])
    return None


@dataclass(frozen=True, slots=True)
class Decision:
    before: Snapshot
    disposition: Disposition

    def __post_init__(self):
        if type(self.before) is not Snapshot or type(self.disposition) is not Disposition:
            raise ValueError("Invalid decision token")

    @classmethod
    def from_boundary(cls, before, disposition, *, action=None, args=None):
        # Preserve direction to fallback without recording the fallback reply.
        if disposition is Disposition.EXPLICIT_HANDOVER:
            if choice_for(action, args) is not Choice.HANDOVER:
                disposition = Disposition.INVALID
        return cls(before, disposition)

    def complete(self, *, action, args, succeeded):
        if self.disposition is Disposition.EXPLICIT_HANDOVER:
            # This acknowledges the explicit decision, not utility or success
            # of the subsequent controller. Fallback inputs cannot affect it.
            return Lesson(self.before, Choice.HANDOVER)
        if self.disposition is not Disposition.DIRECT or succeeded is not True:
            return None
        choice = choice_for(action, args)
        if choice is None or choice is Choice.HANDOVER:
            return None
        return Lesson(self.before, choice)


@dataclass(frozen=True, slots=True)
class Lesson:
    before: Snapshot
    choice: Choice

    def __post_init__(self):
        if type(self.before) is not Snapshot or type(self.choice) is not Choice:
            raise ValueError("Invalid typed lesson")

    def row(self):
        return {"schema": 1, "choice": self.choice.value, **self.before.structured_facts()}


def render_v1(snapshot):
    """Exact system/user messages required by the v1 training format.

    Contract-stamped serving uses these messages before routing. Legacy models
    keep their existing path; this renderer has no collection or storage effects.
    """
    if type(snapshot) is not Snapshot:
        raise ValueError("Not a typed snapshot")
    compiled = compile_row(Lesson(snapshot, Choice.AROUND).row())
    return compiled["messages"][:2]


def strict_reply_choice(reply):
    """Score a parsed reply without retaining thought, feeling or raw args."""
    if type(reply) is not dict or reply.keys() != {"thought", "feeling", "action", "args"}:
        return None
    if type(reply["thought"]) is not str or type(reply["feeling"]) is not str:
        return None
    return choice_for(reply["action"], reply["args"])


def evaluate(predictions, independent_labels):
    """Separate legal shape, exact decision accuracy and a constant baseline."""
    predictions, labels = tuple(predictions), tuple(independent_labels)
    if not labels or len(predictions) != len(labels) or any(type(x) is not Choice for x in labels):
        raise ValueError("Require aligned predictions and independent typed labels")
    found = tuple(map(strict_reply_choice, predictions))
    n = len(labels)
    return {
        "rows": n,
        "legal_rate": sum(x is not None for x in found) / n,
        "meets_legal_gate": sum(x is not None for x in found) * 10 >= n * 9,
        "exact_rate": sum(x is y for x, y in zip(found, labels)) / n,
        "always_around_rate": sum(x is Choice.AROUND for x in labels) / n,
    }


assert set(c.value for c in Choice) == CHOICES.keys()
