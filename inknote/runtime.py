"""Locate an installation's local assets without depending on the caller's directory."""

from collections import defaultdict
from importlib.metadata import PackageNotFoundError, version
import os
from pathlib import Path
import platform
import sys

from . import __version__
from .common import asset_registry, read_json


def defaults():
    installed = Path(sys.prefix)
    config = installed.parent / "inknote.local.json"
    local = read_json(config) if (installed / "pyvenv.cfg").is_file() and config.is_file() else {}
    cache = os.environ.get("INKNOTE_MODEL_CACHE") or local.get("model_cache") or "models"
    eruku = os.environ.get("INKNOTE_ERUKU_PYTHON") or local.get("eruku_python")
    return Path(cache), Path(eruku) if eruku else None


def doctor(cache, eruku_python):
    groups = defaultdict(list)
    for row in asset_registry()["assets"]:
        path = cache / row["path"]
        groups[row["group"]].append((row["path"], path.is_file() and path.stat().st_size == row["size"]))
    packages = {}
    for package in ("numpy", "pymupdf", "torch", "torchvision", "transformers", "rapidocr-onnxruntime", "mcp"):
        try:
            packages[package] = version(package)
        except PackageNotFoundError:
            packages[package] = None
    local = {group: {"present": sum(ready for _, ready in entries), "total": len(entries),
                     "missing": [name for name, ready in entries if not ready]} for group, entries in groups.items()}
    pen = dict(groups["pengpt"])
    return dict(tool_version=__version__, runtime=platform.python_version(), platform=platform.system(), cache=str(cache.resolve()),
                packages=packages, models=local,
                pengpt_render_assets_present=pen["pengpt/data/hand.npz"] and pen["pengpt/inference/pen.py"],
                eruku_environment_present=bool(eruku_python and eruku_python.is_file()))
