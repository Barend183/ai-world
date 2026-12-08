"""CPU-only regression for the functions in the standalone Kaggle script."""
import ast
import random
import unittest
from pathlib import Path


script = Path(__file__).with_name("train.py")
tree = ast.parse(script.read_text(encoding="utf-8"))
scope = {"random": random}
helpers = [node for node in tree.body if isinstance(node, ast.FunctionDef)
           and node.name in {"_lesson_input", "_split_lessons"}]
exec(compile(ast.Module(body=helpers, type_ignores=[]), str(script), "exec"), scope)
split = scope["_split_lessons"]
key = scope["_lesson_input"]


def lesson(i, answer="look", system="world"):
    return {"messages": [{"role": "system", "content": system},
                         {"role": "user", "content": f"scene {i}"},
                         {"role": "assistant", "content": answer}]}


class LessonSplitTests(unittest.TestCase):
    def test_no_input_leaks_and_selected_training_rows_still_count_twice(self):
        examples = [lesson(i) for i in range(120)] + [lesson(i) for i in range(30)]
        train, held, unique_train = split(examples)
        train_keys, held_keys = {key(ex) for ex in train}, {key(ex) for ex in held}
        self.assertFalse(train_keys & held_keys)
        self.assertEqual((len(train_keys), unique_train, len(held), len(held_keys)),
                         (100, 100, 20, 20))
        expected = [ex for ex in examples if key(ex) in train_keys]
        self.assertCountEqual([str(ex) for ex in train], [str(ex) for ex in expected])
        self.assertGreater(len(train), unique_train)

    def test_alternative_answers_share_input_and_only_one_gets_scored(self):
        examples = [lesson(i) for i in range(100)]
        _, held, _ = split(examples)
        alternate = lesson(int(held[0]["messages"][1]["content"].split()[-1]), "walk")
        train, expanded_held, _ = split(examples + [alternate])
        self.assertEqual(expanded_held, held)
        self.assertNotIn(key(alternate), {key(ex) for ex in train})
        self.assertNotEqual(key(lesson(0)), key(lesson(0, system="different")))

    def test_rejects_inflated_but_too_small_dataset(self):
        with self.assertRaisesRegex(ValueError, "distinct inputs"):
            split([lesson(i) for i in range(39)] * 10)


if __name__ == "__main__":
    unittest.main()
