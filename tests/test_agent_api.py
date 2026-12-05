import asyncio
from importlib.util import find_spec
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from inknote.common import MATH_STYLE_HELP
from inknote.mcp_server import LocalTool, make_server


ROOT = Path(__file__).resolve().parents[1]


class AgentAPITests(unittest.TestCase):
    def test_doctor_json_when_launched_from_another_directory(self):
        with tempfile.TemporaryDirectory(prefix="inknote unrelated ") as folder:
            cache = Path(folder) / ".." / Path(folder).name / "模型 Cache"
            env = dict(os.environ, PYTHONPATH=str(ROOT), PYTHONUTF8="1")
            result = subprocess.run([sys.executable, "-m", "inknote", "--json", "doctor", "--cache", str(cache)],
                                    cwd=folder, env=env, encoding="utf-8", capture_output=True, check=True)
            response = json.loads(result.stdout)
            self.assertTrue(response["ok"])
            self.assertEqual(response["result"]["cache"], str(cache.resolve()))
            self.assertFalse(response["result"]["pengpt_render_assets_present"])

    def test_math_style_cli_help(self):
        for command in ("render", "worksheet"):
            with self.subTest(command=command):
                result = subprocess.run([sys.executable, "-B", "-X", "utf8", "-m", "inknote", command, "--help"],
                                        cwd=ROOT, encoding="utf-8", capture_output=True, check=True)
                help_text = " ".join(result.stdout.split())
                self.assertIn("--math-style {typeset,handwritten,matched}", help_text)
                self.assertIn(MATH_STYLE_HELP, help_text)
                self.assertIn("handwritten uses generic handwriting contours", help_text)
                self.assertIn("matched to use the profile's measured pen geometry and optional reviewed math glyphs",
                              help_text)
                self.assertIn("falls back to conventional typesetting", help_text)

    @unittest.skipUnless(find_spec("mcp"), "The MCP dependency is optional")
    def test_math_style_mcp_input_schema(self):
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            server = make_server(LocalTool(work, [], work / "models", None))
            tools = {tool.name: tool for tool in asyncio.run(server.list_tools())}

        for name in ("inknote_render", "inknote_worksheet"):
            with self.subTest(tool=name):
                schema = tools[name].inputSchema["properties"]["math_style"]
                self.assertEqual(schema["enum"], ["typeset", "handwritten", "matched"])
                self.assertEqual(schema["default"], "typeset")
                self.assertEqual(schema["description"], MATH_STYLE_HELP)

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
