import json
import tempfile
import unittest
from pathlib import Path

from brain.grow.release import make_marker, same_release, verify_bundle


class ReleaseChecks(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.p = Path(folder.name)
        (self.p / "meta.json").write_text('{"valid": 0.9, "style": 2, "not_for_git": "private"}')
        (self.p / "sprout.gguf").write_bytes(b"GGUF: test bytes")
        (self.p / "Modelfile").write_text("FROM ./sprout.gguf")
        self.marker = make_marker(self.p, 3, "4000", "1", "9")

    def store(self, marker):
        (self.p / "own_brain.json").write_text(json.dumps(marker))

    def test_accepts_90_percent_and_exact_bytes(self):
        self.store(self.marker)
        verify_bundle(self.marker, self.p)
        self.assertEqual(self.marker["version"], 4)
        self.assertNotIn("not_for_git", self.marker)
        self.assertEqual(self.marker["style"], 2)

    def test_low_nan_or_invalid_score_is_rejected(self):
        for score in (0.89, True, float("nan"), float("inf"), 1.2, "0.95"):
            with self.subTest(score=score), self.assertRaises(ValueError):
                (self.p / "meta.json").write_text(json.dumps({"valid": score}))
                make_marker(self.p, 3, "4000", "1", "9")

    def test_old_marker_never_confirms_publication(self):
        old = make_marker(self.p, 3, "3999", "1", "8")
        self.store(old)
        self.assertFalse(same_release(self.marker, old))
        with self.assertRaisesRegex(ValueError, "Git release marker"):
            verify_bundle(self.marker, self.p)

    def test_retried_run_is_distinct(self):
        another_attempt = make_marker(self.p, 3, "4000", "2", "9")
        self.assertFalse(same_release(self.marker, another_attempt))

    def test_model_or_modelfile_corruption_never_imports(self):
        self.store(self.marker)
        for filename in ("sprout.gguf", "Modelfile"):
            path = self.p / filename
            original = path.read_bytes()
            path.write_bytes(b"bad bytes")
            with self.subTest(filename=filename), self.assertRaisesRegex(ValueError, "checksum mismatch"):
                verify_bundle(self.marker, self.p)
            path.write_bytes(original)

    def test_invalid_or_old_marker_fails_closed(self):
        for value in ({}, {"schema": 1}, {"version": 3, "valid": 1.0}):
            self.assertFalse(same_release(value, value))


if __name__ == "__main__":
    unittest.main()
