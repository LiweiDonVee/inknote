"""Download pinned public inference assets. This command has no dataset input."""

import argparse
from pathlib import Path
import shutil
from urllib.request import Request, urlopen

from inknote.common import asset_registry, sha256, within
from range_fetch import range_download


def fetch(row, root):
    path = within(root, row["path"])
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file() and sha256(path) == row["sha256"]:
        return
    if row.get("range"):
        range_download(row["url"], path, row["size"], row["sha256"])
    else:
        partial = path.with_suffix(path.suffix + ".downloading")
        with urlopen(Request(row["url"], headers={"User-Agent": "inknote-local-model-fetch/1"}), timeout=80) as response:
            with partial.open("wb") as stream:
                shutil.copyfileobj(response, stream, length=1024 * 1024)
        if sha256(partial) != row["sha256"]:
            raise ValueError(f"SHA-256 mismatch for {row['path']}")
        partial.replace(path)
    print(f"Verified {row['path']}", flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, required=True)
    p.add_argument("--group", choices=["pengpt", "eruku", "trocr", "printmask", "printmask-vlm"], action="append", required=True)
    p.add_argument("--light-pen", action="store_true", help="Download only the PenGPT inference script, weights and terms")
    a = p.parse_args()
    registry = asset_registry()
    for item in registry["assets"]:
        if item["group"] in a.group:
            if (a.light_pen and item["group"] == "pengpt"
                    and item["path"] not in {"pengpt/LICENSE", "pengpt/inference/pen.py", "pengpt/data/hand.npz"}):
                continue
            fetch(item, a.cache)
