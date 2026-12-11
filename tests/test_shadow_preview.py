import itertools
import json
import unittest

from brain.grow.privacy_preview import CHOICES, OPTIONS, compile_dataset
from brain.grow.shadow_preview import (
    Choice, Decision, Disposition, Snapshot, evaluate, render_v1, strict_reply_choice,
)


def reply(action, args):
    return {"thought": "FICTIONAL_LETTER_MARKER", "feeling": "FICTIONAL_NOTE_MARKER",
            "action": action, "args": args}


def finish(token, action="look", args=None, succeeded=True):
    if args is None:
        args = {"direction": "left"}
    return token.complete(action=action, args=args, succeeded=succeeded)


class ShadowPreviewTest(unittest.TestCase):
    def setUp(self):
        self.before = Snapshot(0, 1, 0, 0, 2)

    def test_same_fallback_only_explicit_handover_is_labelled(self):
        for reason in Disposition:
            if reason is Disposition.DIRECT:
                continue
            handover = reason is Disposition.EXPLICIT_HANDOVER
            token = Decision.from_boundary(self.before, reason, action="hand_over", args={})
            result = finish(token)
            self.assertEqual(result is not None, handover)
            if handover:
                self.assertIs(result.choice, Choice.HANDOVER)
                self.assertIs(finish(token, succeeded=False).choice, Choice.HANDOVER)
        for bad in (None, {"anything": "private"}, {"around": True}, []):
            invalid = Decision.from_boundary(self.before, Disposition.EXPLICIT_HANDOVER,
                                             action="hand_over", args=bad)
            self.assertIsNone(finish(invalid))

    def test_pre_action_snapshot_and_strict_execution(self):
        token = Decision.from_boundary(self.before, Disposition.DIRECT)
        after = Snapshot(0, 1, 1, 0, 2)
        self.assertIsNot(after, token.before)
        intent = {"direction": "left"}
        lesson = finish(token, args=intent)
        intent["direction"] = "right"
        self.assertEqual(lesson.row()["location"], "study")
        self.assertIs(lesson.choice, Choice.LEFT)
        self.assertIsNone(finish(token, succeeded=False))
        self.assertIsNone(finish(token, succeeded=1))
        for bad in ({"direction": "left", "around": True}, {"direction": "left", "room": "study"},
                    {"direction": "left", "compare": False}, {"around": 1}, {"direction": "down"},
                    {"direction": "left", "url": "FICTIONAL_PRIVATE_URL"}, ["left"]):
            self.assertIsNone(finish(token, args=bad))
        with self.assertRaises(ValueError):
            Snapshot(0, True, 0, 0, 2)

    def test_contract_accepts_all_and_rejects_unknown_shapes(self):
        for choice in Choice:
            _, action, args = CHOICES[choice.value]
            self.assertIs(strict_reply_choice(reply(action, args)), choice)
        for action, args in (("action", {}), ("snapshot", {}), ("look", {"direction": "up"}),
                             ("look", {"direction": "left", "around": True}), ("look", []),
                             ("hand_over", {"direction": "left"})):
            self.assertIsNone(strict_reply_choice(reply(action, args)))
        self.assertIsNone(strict_reply_choice({"action": "hand_over", "args": {}}))
        self.assertIsNone(strict_reply_choice(dict(reply("hand_over", {}), extra="private")))

    def test_gate_and_utility_are_separate(self):
        labels = [Choice.LEFT] * 4 + [Choice.RIGHT] * 4 + [Choice.AROUND, Choice.HANDOVER]
        reversed_directions = [reply("look", {"direction": "right"})] * 4
        reversed_directions += [reply("look", {"direction": "left"})] * 4
        report = evaluate(reversed_directions + [reply("look", {"around": True}),
                                                  reply("snapshot", {})], labels)
        self.assertEqual(report["legal_rate"], .9)
        self.assertTrue(report["meets_legal_gate"])
        self.assertEqual(report["exact_rate"], .1)
        self.assertEqual(report["always_around_rate"], .1)
        self.assertFalse(evaluate(reversed_directions + [None, None], labels)["meets_legal_gate"])

    def test_coverage_and_rendered_bytes(self):
        all_snapshots = [Snapshot(*idx) for idx in itertools.product(
            *(range(len(v)) for v in OPTIONS.values()))]
        narrow = [s for s in all_snapshots if s.location == s.ready == 0]
        self.assertEqual(len(all_snapshots), 192)
        self.assertEqual(len(narrow), 24)
        def row(s):
            return finish(Decision.from_boundary(s, Disposition.DIRECT)).row()
        with self.assertRaisesRegex(ValueError, "distinct"):
            compile_dataset([row(s) for s in narrow] * 7)
        payload = compile_dataset([row(s) for s in all_snapshots])
        self.assertNotIn(b"FICTIONAL_", payload)
        self.assertEqual(json.loads(payload.splitlines()[0])["messages"][:2],
                         render_v1(all_snapshots[0]))
        self.assertEqual(len({json.loads(line)["messages"][1]["content"]
                              for line in payload.splitlines()}), 192)
