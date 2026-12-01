import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from inknote.mcp_server import LocalTool


ROOT = Path(__file__).resolve().parents[1]


class AgentAPITests(unittest.TestCase):
    def test_doctor_json_when_launched_from_another_directory(self):
        with tempfile.TemporaryDirectory(prefix="inknote unrelated ") as folder:
            cache = Path(folder) / "模型 Cache"
            env = dict(os.environ, PYTHONPATH=str(ROOT), PYTHONUTF8="1")
            result = subprocess.run([sys.executable, "-m", "inknote", "--json", "doctor", "--cache", str(cache)],
                                    cwd=folder, env=env, encoding="utf-8", capture_output=True, check=True)
            response = json.loads(result.stdout)
            self.assertTrue(response["ok"])
            self.assertEqual(response["result"]["cache"], str(cache))
            self.assertFalse(response["result"]["pengpt_render_assets_present"])

    def test_mcp_configured_roots(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            work, inputs = root / "work", root / "samples"
            work.mkdir()
            inputs.mkdir()
            sample = inputs / "来源 样例.txt"
            sample.write_text("Open the notebook.", encoding="utf-8")
            stranger = root / "outside.txt"
            stranger.touch()
            tool = LocalTool(work, [inputs], work / "models", None)
            self.assertEqual(tool.read_path(sample), sample.resolve())
            self.assertEqual(tool.output("new render"), (work / "new render").resolve())
            with self.assertRaisesRegex(ValueError, "outside"):
                tool.read_path(stranger)
            with self.assertRaisesRegex(ValueError, "inside"):
                tool.output("../unexpected")
            with self.assertRaises(FileExistsError):
                tool.output("new render")


if __name__ == "__main__":
    unittest.main()
