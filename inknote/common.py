import hashlib
import json
import os
from pathlib import Path
import re
import sys
from typing import Literal


ENGLISH = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789 .,!?;:'\"-()"
WORD = re.compile(r"[A-Za-z]+(?:['-][A-Za-z]+)*\Z")

MathStyle = Literal["typeset", "handwritten", "matched"]
DEFAULT_MATH_STYLE: MathStyle = "typeset"
MATH_STYLE_HELP = (
    "typeset uses conventional math glyphs. handwritten uses generic handwriting contours. "
    "Choose matched to use the profile's measured pen geometry and optional reviewed math glyphs. "
    "If a handwriting mode cannot draw a formula, it falls back to conventional typesetting "
    "and records the reason in the manifest's math_fallback field."
)


def sha256(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() if hasattr(hashlib, "file_digest") else _digest(stream)


def _digest(stream):
    digest = hashlib.sha256()
    for block in iter(lambda: stream.read(1024 * 1024), b""):
        digest.update(block)
    return digest.hexdigest()


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def write_json(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def within(root, relative):
    root = Path(root).resolve()
    path = (root / relative).resolve()
    if not path.is_relative_to(root):
        raise ValueError(f"Path is outside {root}: {relative}")
    return path


def instance_seed(seed, label):
    return int.from_bytes(hashlib.sha256(f"{seed}:{label}".encode()).digest()[:4], "big")


def offline_env():
    """Build a worker environment without consulting secret values or dotenv files."""
    allowed = ("SystemRoot", "WINDIR", "PATH", "TEMP", "TMP", "USERPROFILE", "APPDATA", "LOCALAPPDATA",
               "SYSTEMDRIVE", "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMDATA", "COMSPEC", "PATHEXT")
    env = {key: os.environ[key] for key in allowed if key in os.environ}
    env.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1",
               DO_NOT_TRACK="1", PYTHONUTF8="1", OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1",
               TOKENIZERS_PARALLELISM="false", TORCH_FORCE_WEIGHTS_ONLY_LOAD="1")
    return env


def block_network(*, worker=True):
    """Deny Python socket use in audited local workers and verify the active guard."""
    import socket

    def deny(event, args):
        if event in {"socket.connect", "socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr",
                     "socket.getnameinfo", "socket.sendto", "socket.sendmsg"}:
            raise PermissionError("Network disabled in this inference worker")
        if worker and event in {"subprocess.Popen", "os.system", "os.startfile"}:
            raise PermissionError("Child processes disabled in this inference worker")

    sys.addaudithook(deny)
    for probe in (lambda: socket.getaddrinfo("localhost", 443),
                  lambda: socket.create_connection(("127.0.0.1", 9), timeout=0.1)):
        try:
            probe()
        except PermissionError:
            continue
        raise RuntimeError("Offline guard did not block the network probe")
    if worker and any(key.upper().startswith("ANTHROPIC_") for key in os.environ):
        raise RuntimeError("An Anthropic credential variable is present in the worker")


def normalize_text(text):
    return " ".join(text.split())


def asset_registry():
    return read_json(Path(__file__).resolve().with_name("models.lock.json"))


def verify_assets(cache, files):
    registry = asset_registry()
    lock = {row["path"]: row["sha256"] for row in registry["assets"]}
    for name in files:
        path = within(cache, name)
        if not path.is_file() or sha256(path) != lock[name]:
            raise ValueError(f"Missing or modified pinned file: {name}")
