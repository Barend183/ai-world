import hashlib
import itertools
import unittest

from brain.grow.privacy_preview import OPTIONS, compile_dataset, compile_row, verify_payload


def fixture_rows(distinct, count):
    keys = list(OPTIONS)
    states = [dict(zip(keys, values)) for values in itertools.product(*OPTIONS.values())]
    return [dict(states[i % distinct], schema=1, choice="look_around") for i in range(count)]


class StructuredGrowTest(unittest.TestCase):
    def test_known_fact_and_choice(self):
        messages = compile_row(fixture_rows(1, 1)[0])["messages"]
        self.assertEqual([m["role"] for m in messages], ["system", "user", "assistant"])
        self.assertIn('"action": "look"', messages[2]["content"])

    def test_never_accepts_mixed_legacy_rows(self):
        with self.assertRaises(ValueError):
            compile_row({"in": "LETTER_CANARY", "out": "NOTEBOOK_CANARY"})

    def test_rejects_canaries_in_any_field(self):
        row = fixture_rows(1, 1)[0]
        for value in ("LETTER_CANARY", "NOTEBOOK_CANARY"):
            for field in (*row, "irrelevant"):
                with self.subTest(field=field, value=value), self.assertRaises(ValueError) as e:
                    compile_dataset([row, dict(row, **{field: value})])
                self.assertNotIn(value, str(e.exception))

    def test_nested_args_and_lookalike_schema_cannot_enter(self):
        row = fixture_rows(1, 1)[0]
        for bad in (dict(row, choice={"action": "look", "args": {"text": "NOTEBOOK_CANARY"}}),
                    dict(row, schema=True), dict(row, choice="look_around\nLETTER_CANARY")):
            with self.assertRaises(ValueError):
                compile_row(bad)

    def test_149_vs_150_rows(self):
        with self.assertRaisesRegex(ValueError, "eligible"):
            compile_dataset(fixture_rows(40, 149))
        self.assertEqual(len(compile_dataset(fixture_rows(40, 150)).splitlines()), 150)

    def test_39_vs_40_distinct_prompts(self):
        with self.assertRaisesRegex(ValueError, "distinct"):
            compile_dataset(fixture_rows(39, 150))
        self.assertTrue(compile_dataset(fixture_rows(40, 150)))

    def test_fresh_readback_does_not_allow_a_stale_mount(self):
        clean = compile_dataset(fixture_rows(40, 150))
        expected = hashlib.sha256(clean).hexdigest()
        self.assertIs(verify_payload(clean, expected), clean)
        for mounted in (b"old file with LETTER_CANARY", clean + b"\n"):
            with self.assertRaisesRegex(ValueError, "do not match"):
                verify_payload(mounted, expected)
        for missing in (None, "", "not a hash"):
            with self.assertRaisesRegex(ValueError, "expected lesson digest"):
                verify_payload(clean, missing)


if __name__ == "__main__":
    unittest.main()
