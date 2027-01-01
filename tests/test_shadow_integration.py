"""Synthetic-only tests of the real Session.turn routing and execution boundary."""
import ast
import itertools
import json
import random
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from brain import apprentice, llm, mind
from brain.grow.integration_preview import ShadowProbe, classify, snapshot
from brain.grow.privacy_preview import CHOICES, OPTIONS, compile_dataset, compile_row
from brain.grow.shadow_preview import CONTRACT, Choice, Disposition, Snapshot, render_v1
from brain.grow.training_contract import dataset_contract, score_reply
from brain.grow.release import make_marker

CANARY = "FICTIONAL_LETTER_NOTEBOOK_PRIVATE_URL_CANARY"


def reply(action="look", args=None, **extra):
    return dict(thought=CANARY, feeling=CANARY, action=action,
                args={"direction": "left"} if args is None else args, **extra)


class FictionalWorld:
    def __init__(self):
        self.home = self.me = {"sessions": 7, "room": "study", "notebook": CANARY,
                               "private": CANARY, "plan": {"steps": [CANARY]}}
        self.config = {"steps_per_session": {"scripted": 6}, "page_chars": {"scripted": 10},
                       "shelf_catalog_size": {"scripted": 1}, "utc_offset_hours": 2}
        self.specimens = []
        self.recent = []
        self.log = Mock()
        self.pending_notes = Mock(return_value=[])

    @contextmanager
    def being(self, person):
        old, self.me = self.me, person
        try:
            yield person
        finally:
            self.me = old


class Harness(mind.Session):
    def _context(self, step):
        return f"head\n== Our letters lately ==\n{CANARY}\n== My notebook ==\n{CANARY}"

    def _system(self):
        return "fictional system"

    def act(self, thought, action, args):
        self.executed.append((action, dict(args)))
        self.world.me["room"] = CANARY
        args["direction"] = "right"   # execution cannot rewrite the pre-action label
        if self.fail_action:
            raise ValueError(CANARY)
        return CANARY


class IntegrationTest(unittest.TestCase):
    def setUp(self):
        # Any accidental real network operation or old transcript recording fails the test.
        for target, kwargs in (
            ("socket.socket", {"side_effect": AssertionError("network forbidden")}),
            ("brain.apprentice.record", {"side_effect": AssertionError("legacy recording forbidden")}),
            ("brain.apprentice.want", {"return_value": True}),
            ("brain.apprentice.slip", {}), ("brain.apprentice.handed", {}),
            ("brain.apprentice.outcome", {}), ("brain.mailbox.collect", {}),
        ):
            p = patch(target, **kwargs)
            self.addCleanup(p.stop)
            setattr(self, target.rsplit(".", 1)[-1], p.start())
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = patch("brain.world.WORLD", self.tmp.name)
        p.start()
        self.addCleanup(p.stop)

    def harness(self, own_reply=None, *, probe=True, contract=None, fallback=None):
        w = FictionalWorld()
        chain = SimpleNamespace(current=SimpleNamespace(kind="scripted", label="fictional", sees=True),
                                think=Mock(return_value=json.dumps(fallback or reply())), budget=lambda: 50)
        s = Harness(w, chain, shadow_probe=ShadowProbe() if probe else None)
        s._own = SimpleNamespace(grown=False, contract=contract,
                                think=Mock(return_value=json.dumps(own_reply or reply())))
        s.weather = SimpleNamespace(at=Mock(return_value={"env_daylight": 1}))
        s.ready = []
        s.executed, s.fail_action = [], False
        return s

    def test_successful_direct_uses_pre_action_state_and_effective_args_once(self):
        s = self.harness()
        self.assertTrue(s.turn())
        self.assertEqual(s.executed, [("look", {"direction": "left"})])
        self.assertEqual(s.shadow_probe.dispositions, [Disposition.DIRECT])
        self.assertEqual(s.shadow_probe.rows[0]["choice"], "look_left")
        self.assertEqual(s.shadow_probe.rows[0]["location"], "study")
        self.assertEqual(s.world.me["room"], CANARY)
        s._learn("look", True)
        self.assertEqual(len(s.shadow_probe.rows), 1)
        self.outcome.assert_called_once_with(s.world.me, True)
        self.assertNotIn(CANARY, json.dumps(s.shadow_probe.rows))
        self.assertFalse(hasattr(s, "_lesson"))

    def test_failed_execution_has_no_positive_lesson(self):
        s = self.harness()
        s.fail_action = True
        s.turn()
        self.assertEqual(s.shadow_probe.rows, [])
        self.outcome.assert_called_once_with(s.world.me, False)

    def test_handover_is_recorded_before_unavailable_fallback(self):
        s = self.harness(reply("hand_over", {}))
        def unavailable(*args):
            self.assertEqual(s.shadow_probe.rows[0]["choice"], "hand_over")
            raise llm.BrainUnavailable("fictional unavailable")
        s.chain.think.side_effect = unavailable
        with self.assertRaises(llm.BrainUnavailable):
            s.turn()
        self.assertEqual(len(s.shadow_probe.rows), 1)
        self.assertEqual(s.executed, [])
        self.handed.assert_called_once()

    def test_handover_label_survives_generic_fallback_or_execution_failure(self):
        for reason in ("model", "action"):
            s = self.harness(reply("hand_over", {}))
            if reason == "model": s.chain.think.side_effect = ValueError(CANARY)
            else: s.fail_action = True
            s.turn()
            self.assertEqual(len(s.shadow_probe.rows), 1)
            self.assertEqual(s.shadow_probe.rows[0]["choice"], "hand_over")

    def test_real_look_execution_with_synthetic_pixels_and_no_world_io(self):
        for available in (True, False):
            s = self.harness()
            s.act = mind.Session.act.__get__(s)
            s.world.room = lambda key: {"id": "study", "name": "Fictional study"}
            with patch("brain.pixels.see", return_value=b"fictional pixels" if available else None):
                s.turn()
            self.assertEqual(len(s.shadow_probe.rows), int(available))
            if available:
                self.assertEqual(s.world.me["facing"], 3)
                self.assertEqual(s.shadow_probe.rows[0]["choice"], "look_left")

    def test_probe_boundary_never_receives_raw_reply_or_arguments(self):
        s = self.harness(reply(args={"direction": "left", "private": {"text": CANARY}}))
        with patch.object(s.shadow_probe, "boundary", wraps=s.shadow_probe.boundary) as boundary:
            s.turn()
        self.assertNotIn(CANARY, str(boundary.call_args))
        self.assertEqual(boundary.call_args.kwargs, {"action": None, "args": None})

    def test_same_fallback_only_explicit_handover_yields_label(self):
        cases = [
            (reply("hand_over", {}), Disposition.EXPLICIT_HANDOVER),
            (reply("not_an_action", {}), Disposition.INVALID),
            (reply("write_private", {"text": CANARY}), Disposition.OUT_OF_LANE),
            (reply("hand_over", {"text": CANARY}), Disposition.INVALID),
        ]
        for proposed, expected in cases:
            with self.subTest(expected=expected, action=proposed["action"]):
                s = self.harness(proposed)
                s.turn()
                self.assertEqual(s.shadow_probe.dispositions, [expected])
                self.assertEqual(len(s.shadow_probe.rows), int(expected is Disposition.EXPLICIT_HANDOVER))
                self.assertEqual(s.executed[0][0], "look")
                if s.shadow_probe.rows:
                    self.assertEqual(s.shadow_probe.rows[0]["choice"], "hand_over")

    def test_every_skip_uses_fallback_without_learning_it(self):
        for reason in ("missing", "first", "picture", "letters", "time", "share"):
            with self.subTest(reason=reason):
                s = self.harness()
                if reason == "missing": s._own = None
                if reason == "first": s.step = 0
                if reason == "picture": s.pictures = [(CANARY, "image/png", b"fictional")]
                if reason == "letters": s.world.pending_notes.return_value = [{"text": CANARY}]
                if reason == "time": s.woke_at = 0
                with patch("brain.apprentice.want", return_value=reason != "share"):
                    s.turn()
                self.assertEqual(s.shadow_probe.dispositions, [Disposition.SKIPPED])
                self.assertEqual(s.shadow_probe.rows, [])
                s.chain.think.assert_called_once()

    def test_model_errors_are_invalid_and_never_fallback_labels(self):
        for bad in ("no json", "[]", llm.BrainUnavailable(CANARY), RuntimeError(CANARY)):
            s = self.harness()
            if isinstance(bad, Exception): s._own.think.side_effect = bad
            else: s._own.think.return_value = bad
            s.turn()
            self.assertEqual(s.shadow_probe.dispositions, [Disposition.INVALID])
            self.assertEqual(s.shadow_probe.rows, [])

    def test_extra_fields_nested_private_args_and_aliases_are_ineligible(self):
        for proposed in (reply(extra=CANARY), reply(args={"around": True, "url": CANARY}),
                         reply(args={"direction": {"text": CANARY}}), reply(args={"around": 1}),
                         reply("look_around", {}), {"action": "look", "args": {"around": True}},
                         reply("look", {"direction": "left", "compare": False})):
            s = self.harness(proposed)
            s.turn()
            self.assertEqual(s.shadow_probe.rows, [])

    def test_disabled_probe_never_records_legacy_lessons(self):
        s = self.harness(probe=False)
        s.turn()
        self.record.assert_not_called()
        s.weather.at.assert_not_called()
        self.assertEqual(list(Path(self.tmp.name).iterdir()), [])

    def test_companion_never_creates_host_lessons(self):
        s = self.harness()
        s.me = dict(s.me, id="fictional-companion")
        s.turn()
        self.assertEqual(s.shadow_probe.rows, [])
        self.assertEqual(s.shadow_probe.dispositions, [])

    def test_shadow_state_failure_disables_observation_but_keeps_legacy_routing(self):
        for reason in ("weather", "ready"):
            s = self.harness()
            if reason == "weather": s.weather = None
            else: s.ready = "x"
            s.turn()
            self.assertEqual(len(s.executed), 1)
            self.assertEqual(s.shadow_probe.rows, [])

    def test_low_budget_and_next_turn_do_not_reuse_a_decision(self):
        s = self.harness()
        s.chain.budget = lambda: 2
        self.assertFalse(s.turn())
        self.assertEqual(s.shadow_probe.rows, [])
        s.chain.budget = lambda: 50
        s.world.pending_notes.return_value = [{"text": CANARY}]
        s.turn()
        self.assertEqual(s.shadow_probe.rows, [])

    def test_structured_serving_receives_exact_compiler_messages_without_private_context(self):
        s = self.harness(contract=CONTRACT)
        s.turn()
        args = s._own.think.call_args.args
        self.assertEqual(list(args), [m["content"] for m in render_v1(s._shadow_before)])
        self.assertNotIn(CANARY, "".join(args))

    def test_legacy_serving_retains_its_existing_compact_prompt(self):
        s = self.harness()
        s.turn()
        self.assertEqual(s._own.think.call_args.args[1], apprentice.compact(s._context(2)))

    def test_unknown_contract_or_missing_state_fails_closed(self):
        for unknown in (True, False):
            s = self.harness(contract="unsupported" if unknown else CONTRACT)
            if not unknown: s.weather = None
            s.turn()
            s._own.think.assert_not_called()
            s.chain.think.assert_called_once()
            self.assertEqual(s.shadow_probe.rows, [])

    def test_structured_illegal_reply_falls_back_without_executing_it(self):
        s = self.harness(reply("look", {"url": CANARY}), contract=CONTRACT)
        s.turn()
        s.chain.think.assert_called_once()
        self.assertEqual(s.shadow_probe.rows, [])
        self.assertEqual(s.executed[0][1], {"direction": "left"})


class ContractTest(unittest.TestCase):
    def test_state_boundaries_and_rejection_do_not_copy_values(self):
        for step, expected in ((1, 0), (2, 0), (3, 1), (4, 1), (5, 2), (6, 2)):
            self.assertEqual(snapshot(step=step, steps=6, daylight=1, in_study=True,
                                      ready_count=0, hour=5).phase, expected)
        for hour, period in ((4, 3), (5, 0), (11, 0), (12, 1), (16, 1), (17, 2), (20, 2), (21, 3)):
            self.assertEqual(snapshot(step=2, steps=6, daylight=0, in_study=False,
                                      ready_count=8, hour=hour), Snapshot(0, 1, 1, 2, period))
        good = dict(step=2, steps=6, daylight=1, in_study=True, ready_count=0, hour=5)
        for key in good:
            for bad in (CANARY, None, [], -1, 1.5):
                with self.subTest(key=key, bad=type(bad).__name__), self.assertRaises(ValueError):
                    snapshot(**dict(good, **{key: bad}))
        for key in ("step", "steps", "daylight", "ready_count", "hour"):
            with self.assertRaises(ValueError): snapshot(**dict(good, **{key: True}))

    def test_all_five_choices_across_192_states_share_training_inference_messages(self):
        count = 0
        for indices in itertools.product(*(range(len(v)) for v in OPTIONS.values())):
            before = Snapshot(*indices)
            for choice in Choice:
                row = dict(schema=1, choice=choice.value, **before.structured_facts())
                example = compile_row(row)
                self.assertEqual(example["messages"][:2], render_v1(before))
                self.assertEqual(dataset_contract([example]), CONTRACT)
                count += 1
        self.assertEqual(count, 960)

    def test_structured_scorer_checks_exact_direction_and_handover_shape(self):
        target = reply("look", {"direction": "left"})
        self.assertEqual(score_reply(reply("look", {"direction": "right"}), target,
                                     contract=CONTRACT, actions=set()), (True, False))
        self.assertEqual(score_reply(target, target, contract=CONTRACT, actions=set()), (True, True))
        self.assertEqual(score_reply(reply("hand_over", {"text": CANARY}), target,
                                     contract=CONTRACT, actions=set()), (False, False))
        self.assertEqual(score_reply(reply("look", {"direction": "right"}), target,
                                     contract=None, actions={"look"}), (True, True))

    def test_mixed_or_noncanonical_structured_training_data_is_rejected(self):
        good = compile_row(dict(schema=1, choice="look_left", **Snapshot(0, 0, 0, 0, 0).structured_facts()))
        legacy = {"messages": [{"role": "system", "content": "legacy"}]}
        for bad in (legacy, dict(good, private=CANARY),
                    {"messages": good["messages"] + [{"role": "user", "content": CANARY}]},
                    {"messages": good["messages"][:2] + [{"role": "assistant", "content": json.dumps(reply())}]}):
            with self.assertRaisesRegex(ValueError, "Invalid or mixed"):
                dataset_contract([good, bad])

    def test_actual_ollama_transport_preserves_messages_and_disables_thinking(self):
        before = Snapshot(0, 0, 0, 0, 0)
        system, user = render_v1(before)
        own = llm.OwnBrain.__new__(llm.OwnBrain)
        own.model, own.host, own.grown, own.contract = "fictional", "http://invalid", True, CONTRACT
        with patch("brain.llm._request", return_value={"message": {"content": json.dumps(reply())}}) as request:
            own.think(system["content"], user["content"])
        body = request.call_args.args[1]
        self.assertEqual(body["messages"], [system, user])
        self.assertIs(body["think"], False)

    def test_marker_keeps_legacy_fresh_and_unknown_contracts_separate(self):
        for marker, grown, expected in (({}, True, None), ({"style": 2}, True, None),
                ({"input_contract": CONTRACT}, True, CONTRACT), ({"input_contract": CONTRACT}, False, None),
                ({"input_contract": {"private": CANARY}}, True, "unsupported")):
            with patch("builtins.open", unittest.mock.mock_open(read_data=json.dumps(marker))):
                self.assertEqual(apprentice.input_contract(grown), expected)

    def test_corrupt_marker_is_unsupported_instead_of_silently_using_legacy(self):
        for malformed in ("not json", "[]", '"string"'):
            with patch("builtins.open", unittest.mock.mock_open(read_data=malformed)):
                self.assertEqual(apprentice.input_contract(True), "unsupported")


class PipelineTest(unittest.TestCase):
    def test_compiler_split_strict_score_and_90_percent_release_gate(self):
        path = Path(__file__).parents[1] / "brain" / "grow" / "train.py"
        tree = ast.parse(path.read_text())
        nodes = [n for n in tree.body if isinstance(n, ast.FunctionDef)
                 and n.name in {"_lesson_input", "_split_lessons", "prompt_of"}]
        scope = {"random": random}
        exec(compile(ast.Module(body=nodes, type_ignores=[]), str(path), "exec"), scope)
        snapshots = [Snapshot(*i) for i in itertools.product(*(range(len(v)) for v in OPTIONS.values()))][:40]
        rows = [dict(schema=1, choice=list(Choice)[i % 5].value, **snapshots[i % 40].structured_facts())
                for i in range(150)]
        payload = compile_dataset(rows)
        self.assertNotIn(CANARY.encode(), payload)
        examples = [json.loads(line) for line in payload.splitlines()]
        self.assertEqual(dataset_contract(examples), CONTRACT)
        train, held, distinct = scope["_split_lessons"](examples)
        key = scope["_lesson_input"]
        self.assertEqual((distinct, len(held)), (20, 20))
        self.assertFalse({key(x) for x in train} & {key(x) for x in held})
        tok = SimpleNamespace(apply_chat_template=Mock(return_value="fictional tokens"))
        scope["tok"] = tok
        scope["prompt_of"](held[0]["messages"])
        self.assertEqual(tok.apply_chat_template.call_args.args[0], held[0]["messages"][:2])
        self.assertEqual(tok.apply_chat_template.call_args.kwargs,
                         dict(tokenize=False, add_generation_prompt=True, enable_thinking=False))
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder)
            (p / "sprout.gguf").write_bytes(b"fictional model")
            (p / "Modelfile").write_text("FROM ./sprout.gguf")
            for good_count in (17, 18):
                scored = [score_reply(json.loads(ex["messages"][2]["content"]) if i < good_count else {},
                                      json.loads(ex["messages"][2]["content"]),
                                      contract=CONTRACT, actions=set()) for i, ex in enumerate(held)]
                valid = sum(legal for legal, _ in scored) / len(held)
                (p / "meta.json").write_text(json.dumps(dict(valid=valid, input_contract=CONTRACT)))
                if good_count == 17:
                    with self.assertRaisesRegex(ValueError, "90%"):
                        make_marker(p, 0, "1", "1", "1")
                else:
                    marker = make_marker(p, 0, "1", "1", "1")
                    self.assertEqual((marker["valid"], marker["input_contract"]), (.9, CONTRACT))
            (p / "meta.json").write_text(json.dumps(dict(valid=1, input_contract=CANARY)))
            with self.assertRaisesRegex(ValueError, "unsupported"):
                make_marker(p, 0, "1", "1", "1")

    def test_paused_workflow_packages_importable_helpers_without_enabling_grow(self):
        root = Path(__file__).parents[1]
        workflow = (root / ".github/workflows/grow.yml").read_text()
        guard = "if: ${{ github.event_name == 'workflow_dispatch' && inputs.preflight_only == true }}"
        self.assertIn(guard, workflow)
        self.assertIn("cp brain/grow/{privacy_preview,shadow_preview,training_contract}.py", workflow)
        with tempfile.TemporaryDirectory() as folder:
            package = Path(folder) / "brain/grow"
            package.mkdir(parents=True)
            for name in ("privacy_preview", "shadow_preview", "training_contract"):
                shutil.copy(root / f"brain/grow/{name}.py", package)
            result = subprocess.run([sys.executable, "-I", "-c",
                "import sys; sys.path.insert(0, sys.argv[1]); "
                "from brain.grow.training_contract import dataset_contract; "
                "assert dataset_contract([]) is None", folder], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
