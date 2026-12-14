"""Unit tests for s6-rc.d/svc-verlihub/finish exit-code handling."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
FINISH_SCRIPT = REPO_ROOT / "s6-rc.d" / "svc-verlihub" / "finish"


class S6FinishScriptTests(unittest.TestCase):
    """Tests exit code translation in s6-rc.d/svc-verlihub/finish."""

    def _run_finish(self, exit_code, signal_num):
        with tempfile.TemporaryDirectory() as tmpdir:
            output_file = Path(tmpdir) / "exitcode"
            env = os.environ.copy()
            env["S6_EXITCODE_FILE"] = str(output_file)
            result = subprocess.run(
                ["sh", str(FINISH_SCRIPT), str(exit_code), str(signal_num)],
                env=env,
                check=True,
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0)
            return output_file.read_text(encoding="utf-8").strip()

    def test_zero_exit_code(self):
        self.assertEqual(self._run_finish(0, 0), "0")

    def test_nonzero_exit_code(self):
        self.assertEqual(self._run_finish(1, 0), "1")

    def test_signal_exit_code_adds_128(self):
        self.assertEqual(self._run_finish(256, 15), "143")


if __name__ == "__main__":
    unittest.main()
