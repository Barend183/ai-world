"""Pure helpers shared by the paused trainer and its CPU-only regression tests."""
import json

from .privacy_preview import SYSTEM, compile_row
from .shadow_preview import CONTRACT, strict_reply_choice


def dataset_contract(examples):
    """A structured dataset must consist entirely of canonical compiler output."""
    def structured(example):
        try:
            return example["messages"][0]["content"] == SYSTEM
        except (KeyError, IndexError, TypeError):
            return False
    if not any(structured(ex) for ex in examples):
        return None
    for example in examples:
        try:
            messages = example["messages"]
            facts = json.loads(messages[1]["content"])
            choice = strict_reply_choice(json.loads(messages[2]["content"]))
            canonical = compile_row(dict(facts, schema=1, choice=choice.value))
            if example != canonical:
                raise ValueError
        except (KeyError, IndexError, TypeError, AttributeError, ValueError):
            raise ValueError("Invalid or mixed structured training data") from None
    return CONTRACT


def score_reply(reply, target, *, contract, actions):
    if contract == CONTRACT:
        found, expected = strict_reply_choice(reply), strict_reply_choice(target)
        return found is not None, found is not None and found is expected
    if contract is not None:
        raise ValueError("Unsupported training input contract")
    valid = isinstance(reply, dict) and reply.get("action") in actions and isinstance(reply.get("thought"), str)
    return valid, valid and reply["action"] == target.get("action")
