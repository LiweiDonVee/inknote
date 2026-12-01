"""Check a local MCP installation against the CLI with public or synthetic inputs."""

from argparse import ArgumentParser
import asyncio
import json
from pathlib import Path
import shutil
import subprocess
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from inknote.common import offline_env, read_json


EXAMPLES = Path(__file__).resolve().parent


def entry(module):
    return [sys.executable, "-I", "-B", "-X", "utf8", "-m", module]


def cli(workspace, command, args, cache=None):
    flags = []
    for key, value in args.items():
        flags.extend(("--" + key.replace("_", "-"), str(value)))
    if cache:
        flags.extend(("--cache", str(cache)))
    launched = subprocess.run([*entry("inknote"), "--json", command, *flags], cwd=workspace,
                              encoding="utf-8", capture_output=True, env=offline_env(), check=False)
    if launched.returncode:
        raise RuntimeError(launched.stderr or launched.stdout)
    return json.loads(launched.stdout)["result"]


async def checked_call(session, name, inputs):
    result = await session.call_tool(name, inputs)
    if result.isError or not result.structuredContent:
        raise RuntimeError(f"{name} failed with {result.content}")
    return result.structuredContent


async def verify(workspace, profile, cache):
    workspace.mkdir(parents=True, exist_ok=False)
    subprocess.run([sys.executable, "-I", "-B", str(EXAMPLES / "make_geometry_demo.py"), "--out", "synthetic"],
                   cwd=workspace, env=offline_env(), check=True)
    measure = dict(pdf="synthetic/synthetic.pdf", regions="synthetic/regions.json")
    expected = cli(workspace, "measure", {**measure, "out": "measurement-cli.json"})
    flags = ["--workspace", str(workspace)]
    if cache:
        flags += ["--cache", str(cache)]
    render = None
    if profile:
        if read_json(profile).get("scope") != "public-nist":
            raise ValueError("This smoke check accepts the public NIST profile")
        flags += ["--read-root", str(profile.parent)]
        text = workspace / "text.txt"
        shutil.copyfile(EXAMPLES / "notes-with-math.txt", text)
        render = dict(profile=str(profile), text_file=text.name, seed=27, math_style="matched")
        expected_render = cli(workspace, "render", {**render, "out": "CLI 输出"}, cache)
    params = StdioServerParameters(command=sys.executable, args=[*entry("inknote.mcp_server")[1:], *flags],
                                   cwd=str(workspace), env=offline_env())
    async with stdio_client(params) as (reader, writer):
        async with ClientSession(reader, writer) as session:
            await session.initialize()
            names = {tool.name for tool in (await session.list_tools()).tools}
            if not {"inknote_doctor", "inknote_measure", "inknote_render"} <= names:
                raise RuntimeError("The MCP host did not discover the expected tools")
            await checked_call(session, "inknote_doctor", {})
            actual = await checked_call(session, "inknote_measure", {**measure, "out": "measurement-mcp.json"})
            assert expected["summary"] == actual["summary"]
            assert Path(expected["measurements"]).read_bytes() == Path(actual["measurements"]).read_bytes()
            if render:
                actual_render = await checked_call(session, "inknote_render", {**render, "out": "MCP 输出"})
                assert expected_render["math_fallbacks"] == actual_render["math_fallbacks"] == 0
                assert len(expected_render["png"]) == len(actual_render["png"])
                for cli_png, mcp_png in zip(expected_render["png"], actual_render["png"]):
                    assert Path(cli_png).read_bytes() == Path(mcp_png).read_bytes()
    print(f"CLI and MCP matched on {expected['regions']} regions and {expected['pairs']} pairs.")
    if render:
        print(f"CLI and MCP produced the same {len(expected_render['png'])} public-profile page(s).")


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--profile", type=Path)
    parser.add_argument("--cache", type=Path)
    a = parser.parse_args()
    asyncio.run(verify(a.out.resolve(), a.profile.resolve() if a.profile else None, a.cache.resolve() if a.cache else None))
