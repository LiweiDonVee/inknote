"""Optional local MCP adapter. Arguments are routed to the same CLI implementation."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from typing import Annotated, Any, Literal

from .common import DEFAULT_MATH_STYLE, MATH_STYLE_HELP, MathStyle, offline_env
from .runtime import defaults


Device = Literal["cuda", "cpu"]
AuthoringBackend = Literal["pengpt", "eruku"]
RenderBackend = Literal["pengpt", "eruku", "font"]


class LocalTool:
    def __init__(self, workspace, read_roots, cache, eruku_python):
        self.workspace = workspace.resolve(strict=True)
        self.read_roots = [self.workspace, *[root.resolve(strict=True) for root in read_roots]]
        self.cache = cache.resolve()
        self.eruku_python = eruku_python.resolve() if eruku_python else None
        if not all(root.is_dir() for root in self.read_roots):
            raise ValueError("The workspace and read roots must be directories")

    def read_path(self, name):
        path = self.absolute(name).resolve(strict=True)
        if not any(path.is_relative_to(root) for root in self.read_roots):
            raise ValueError("Input is outside the configured workspace and read roots")
        return path

    def absolute(self, name):
        path = Path(name)
        return path if path.is_absolute() else self.workspace / path

    def write_path(self, name):
        path = self.absolute(name).resolve()
        if path == self.workspace or not path.is_relative_to(self.workspace):
            raise ValueError("Output must be inside the configured workspace")
        return path

    def output(self, name, *, directory=True):
        path = self.write_path(name)
        if directory:
            path.mkdir(parents=True, exist_ok=False)
        elif path.exists():
            raise ValueError("Choose a new output file")
        return path

    def call(self, command, options, *, cache=False, eruku=False):
        argv = [sys.executable, "-I", "-X", "utf8", "-m", "inknote", "--json", command, *map(str, options)]
        if cache:
            argv += ["--cache", str(self.cache)]
        if eruku and self.eruku_python:
            argv += ["--eruku-python", str(self.eruku_python)]
        p = subprocess.run(argv, cwd=Path(__file__).resolve().parents[1], env=offline_env(), stdin=subprocess.DEVNULL, capture_output=True,
                           encoding="utf-8", errors="replace", check=False)
        try:
            result = json.loads(p.stdout)
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"The local {command} command did not return a receipt. Run the CLI directly for diagnostics.") from exc
        if p.returncode or not result.get("ok"):
            raise RuntimeError(result.get("error") or f"Local {command} failed")
        return result["result"]


def make_server(tool):
    from mcp.server.fastmcp import FastMCP
    from pydantic import Field

    # FastMCP reads .env relative to the current directory during initialization.
    caller = Path.cwd()
    with TemporaryDirectory(prefix="inknote-mcp-") as empty:
        os.chdir(empty)
        try:
            server = FastMCP("inknote", instructions="Local scan measurement, reviewed handwriting fitting, A4 rendering and OCR.",
                             log_level="ERROR")
        finally:
            os.chdir(caller)

    @server.tool()
    def inknote_doctor() -> dict[str, Any]:
        """Check which local runtimes and model assets are present. This tool reads no personal samples."""
        return tool.call("doctor", [], cache=True, eruku=True)

    @server.tool()
    def inknote_public_check(out: str, backend: AuthoringBackend = "pengpt", device: Device = "cuda",
                             profile: str | None = None) -> dict[str, Any]:
        """Run the public offline proof before fitting or rendering personal material. Paths are local."""
        option = ["--profile", tool.read_path(profile)] if profile else []
        return tool.call("public-check", ["--backend", backend, "--device", device, *option, "--out", tool.output(out)],
                         cache=True, eruku=backend == "eruku")

    @server.tool()
    def inknote_audit(input: str, out: str, holdout: str | None = None, dpi: int = 220, device: Device = "cuda",
                      verify_visual: bool = False) -> dict[str, Any]:
        """Mask printed and uncertain parts of local scans and reserve a whole PDF for holdout. Returns output paths and counts."""
        source = tool.read_path(input)
        if source.is_dir():
            for entry in source.glob("*.pdf"):
                tool.read_path(str(entry))
        options = ["--holdout", holdout] if holdout else []
        if verify_visual:
            options.append("--verify-visual")
        return tool.call("audit", ["--input", source, "--dpi", dpi, "--device", device, *options,
                                   "--out", tool.output(out)], cache=True)

    @server.tool()
    def inknote_shortlist(dataset: str, out: str, amount: int = 18) -> dict[str, Any]:
        """Create a small review CSV and a contact sheet with page context. Humans fill transcription and status locally."""
        return tool.call("shortlist", ["--dataset", tool.read_path(dataset), "--amount", amount, "--out", tool.output(out)])

    @server.tool()
    def inknote_annotate(dataset: str, boxes: str, out_review: str | None = None) -> dict[str, Any]:
        """Add local pixel rectangles from a JSON file. The audit must be writable in the configured workspace."""
        target = tool.write_path(dataset)
        if not target.exists():
            raise ValueError("Audit does not exist")
        options = ["--out-review", tool.output(out_review, directory=False)] if out_review else []
        return tool.call("annotate", ["--dataset", target, "--boxes", tool.read_path(boxes), *options])

    @server.tool()
    def inknote_coverage(dataset: str, out: str, review: str | None = None) -> dict[str, Any]:
        """Count reviewed characters and available samples separately from OCR drafts."""
        options = ["--review", tool.read_path(review)] if review else []
        return tool.call("coverage", ["--dataset", tool.read_path(dataset), *options, "--out", tool.output(out, directory=False)])

    @server.tool()
    def inknote_measure(pdf: str, regions: str, out: str, threshold: int = 140) -> dict[str, Any]:
        """Measure manually reviewed handwritten regions in a PDF. Use top-left pixel boxes and the source hash."""
        return tool.call("measure", ["--pdf", tool.read_path(pdf), "--regions", tool.read_path(regions),
                                     "--threshold", threshold, "--out", tool.output(out, directory=False)])

    @server.tool()
    def inknote_diagnose(run: str, out: str, profile: str | None = None, reference: str | None = None,
                         review: str | None = None, threshold: int = 140) -> dict[str, Any]:
        """Check a local run's profile and fitted words, and compare reviewed same-text crops when supplied."""
        options = []
        for key, value in (("--profile", profile), ("--reference", reference), ("--review", review)):
            if value is not None:
                options.extend((key, tool.read_path(value)))
        return tool.call("diagnose", ["--run", tool.read_path(run), "--out", tool.write_path(out),
                                      "--threshold", threshold, *options])

    @server.tool()
    def inknote_holdout(dataset: str, out: str, review: str | None = None) -> dict[str, Any]:
        """Prepare the original held-out comparison sheet from the audit, when candidates are available."""
        options = ["--review", tool.read_path(review)] if review else []
        return tool.call("holdout", ["--dataset", tool.read_path(dataset), *options, "--out", tool.output(out)])

    @server.tool()
    def inknote_fit(dataset: str, public_proof: str, out: str, backend: AuthoringBackend = "pengpt",
                    review: str | None = None, image_only_shortlist: str | None = None, device: Device = "cuda") -> dict[str, Any]:
        """Fit PenGPT from locally human-approved words or prepare an Eruku reference. OCR drafts never train PenGPT."""
        option = ["--review", tool.read_path(review)] if review else []
        if image_only_shortlist:
            option += ["--image-only-shortlist", tool.read_path(image_only_shortlist)]
        return tool.call("fit", ["--dataset", tool.read_path(dataset), "--public-proof", tool.read_path(public_proof),
                                 "--backend", backend, "--device", device, *option, "--out", tool.output(out)], cache=True)

    @server.tool()
    def inknote_render(profile: str, text_file: str, out: str, backend: RenderBackend = "pengpt", seed: int = 27,
                       dpi: int = 300, eruku_proof: str | None = None, font: str | None = None,
                       device: Device = "cuda", cfg: float = 1.0, keep_failures: bool = False,
                       math_style: Annotated[MathStyle, Field(description=MATH_STYLE_HELP)] = DEFAULT_MATH_STYLE,
                       math_glyphs: str | None = None) -> dict[str, Any]:
        """Render local UTF-8 English and standalone $$...$$ math to labeled A4 PDF/PNG and PenGPT SVG."""
        opts = ["--eruku-proof", tool.read_path(eruku_proof)] if eruku_proof else []
        if font:
            opts += ["--font", tool.read_path(font)]
        if keep_failures:
            opts.append("--keep-failures")
        if math_glyphs:
            opts += ["--math-glyphs", tool.read_path(math_glyphs)]
        return tool.call("render", ["--profile", tool.read_path(profile), "--text-file", tool.read_path(text_file),
                                    "--backend", backend, "--device", device, "--seed", seed, "--dpi", dpi, "--cfg", cfg,
                                    "--math-style", math_style,
                                    *opts, "--out", tool.output(out)], cache=True, eruku=backend == "eruku")

    @server.tool()
    def inknote_worksheet(template: str, layout: str, profile: str, text_file: str, out: str,
                         seed: int = 27, dpi: int = 300,
                         math_style: Annotated[MathStyle, Field(description=MATH_STYLE_HELP)] = DEFAULT_MATH_STYLE,
                         math_glyphs: str | None = None,
                         ink_finish: Literal["clean", "scan", "scan-contrast"] = "clean",
                         rhythm: Literal["default", "natural"] = "default",
                         pdf_mode: Literal["overlay", "image-only"] = "overlay") -> dict[str, Any]:
        """Add separately generated PenGPT lines to mapped blanks of a local PDF. Preserve the template and label each output page."""
        opts = ["--math-glyphs", tool.read_path(math_glyphs)] if math_glyphs else []
        return tool.call("worksheet", ["--template", tool.read_path(template), "--layout", tool.read_path(layout),
                                       "--profile", tool.read_path(profile), "--text-file", tool.read_path(text_file),
                                       "--seed", seed, "--dpi", dpi, "--math-style", math_style,
                                       "--ink-finish", ink_finish, "--rhythm", rhythm, "--pdf-mode", pdf_mode, *opts,
                                       "--out", tool.output(out)], cache=True)

    @server.tool()
    def inknote_evaluate(runs: list[str], out: str, ocr: Literal["rapidocr", "trocr"] = "rapidocr", seed: int = 27,
                         dataset: str | None = None, holdout_review: str | None = None, device: Device = "cuda") -> dict[str, Any]:
        """Measure local OCR character errors against source text and make a blinded comparison. OCR is a content check."""
        opts = ["--dataset", tool.read_path(dataset)] if dataset else []
        if holdout_review:
            opts += ["--holdout-review", tool.read_path(holdout_review)]
        inputs = [item for run in runs for item in ("--run", tool.read_path(run))]
        if not inputs:
            raise ValueError("Provide at least one rendered run")
        return tool.call("evaluate", [*inputs, *opts, "--ocr", ocr, "--seed", seed, "--device", device,
                                       "--out", tool.output(out)], cache=True)

    return server


def main():
    parser = argparse.ArgumentParser(prog="inknote-mcp", description=__doc__)
    cache, eruku = defaults()
    parser.add_argument("--workspace", type=Path, required=True, help="Existing local directory where the server may write")
    parser.add_argument("--read-root", type=Path, action="append", default=[], help="Extra trusted local input directory, repeatable")
    parser.add_argument("--cache", type=Path, default=cache)
    parser.add_argument("--eruku-python", type=Path, default=eruku)
    args = parser.parse_args()
    try:
        tool = LocalTool(args.workspace, args.read_root, args.cache, args.eruku_python)
        make_server(tool).run(transport="stdio")
    except ModuleNotFoundError as exc:
        if exc.name != "mcp":
            raise
        parser.exit(2, "Install the optional MCP dependencies, using setup.ps1 -Mcp on Windows.\n")


if __name__ == "__main__":
    main()
