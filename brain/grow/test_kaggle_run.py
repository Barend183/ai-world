import subprocess
import unittest

from brain.grow.kaggle_run import submitted_ref, wait, worker_state


class PinnedKaggleRun(unittest.TestCase):
    ref = "owner/sprout-grow/9"

    def state(self, status, ref=None):
        return f'{ref or self.ref} has status "KernelWorkerStatus.{status}"\n'

    def test_exact_submission(self):
        out = 'Kernel version 9 successfully pushed.  Please check progress at https://www.kaggle.com/code/owner/sprout-grow\n'
        self.assertEqual(submitted_ref("owner", "sprout-grow", out), self.ref)
        for malformed in ("", out + out, out + "not valid dataset sources", out.replace("9", "0")):
            with self.assertRaises(ValueError):
                submitted_ref("owner", "sprout-grow", malformed)

    def test_failure_message_is_not_state(self):
        out = self.state("ERROR") + 'Failure message: "Could not complete the requested run"\n'
        self.assertEqual(worker_state(self.ref, out), "ERROR")
        self.assertEqual(wait(self.ref, 1, 0, lambda: out), 2)

    def test_another_version_never_passes(self):
        out = self.state("COMPLETE", "owner/sprout-grow/10")
        self.assertIsNone(worker_state(self.ref, out))
        self.assertEqual(wait(self.ref, 1, 0, lambda: out), 3)

    def test_running_then_complete(self):
        it = iter([self.state("QUEUED"), self.state("RUNNING"), self.state("COMPLETE")])
        self.assertEqual(wait(self.ref, 3, 0, lambda: next(it)), 0)

    def test_query_errors_bounded(self):
        calls = []
        def offline():
            calls.append(1)
            raise subprocess.TimeoutExpired("kaggle", 60)
        self.assertEqual(wait(self.ref, 150, 0, offline, lambda _: None), 3)
        self.assertEqual(len(calls), 5)


if __name__ == "__main__":
    unittest.main()
