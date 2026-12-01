"""Fetch and verify public Hugging Face files whose host prefers byte ranges."""

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
from pathlib import Path
import shutil
from time import sleep
from urllib.request import Request, urlopen

from inknote.common import sha256


def range_download(url, path, total, digest, workers=12):
    if path.is_file() and path.stat().st_size == total and sha256(path) == digest:
        return
    part_dir = path.parent / f".{path.name}.{digest[:12]}.segments"
    part_dir.mkdir(parents=True, exist_ok=True)
    stride = 16 * 1024 * 1024
    spans = [(i, min(total, i + stride)) for i in range(0, total, stride)]

    def fetch(span):
        start, end = span
        part = part_dir / f"{start:012}.bin"
        if part.exists() and part.stat().st_size == end - start:
            return part
        temp = part.with_suffix(".tmp")
        for attempt in range(4):
            headers = {"Range": f"bytes={start}-{end - 1}", "Accept-Encoding": "identity"}
            req = Request(f"{url}?download=true&range={start}&attempt={attempt}", headers=headers)
            try:
                with urlopen(req, timeout=45) as remote, temp.open("wb") as stream:
                    if remote.status != 206 or remote.headers.get("Content-Range") != f"bytes {start}-{end - 1}/{total}":
                        raise ValueError(f"Unexpected range: {remote.status} {remote.headers.get('Content-Range')}")
                    shutil.copyfileobj(remote, stream, length=1024 * 1024)
                if temp.stat().st_size != end - start:
                    raise ValueError("Incomplete HTTP range")
                temp.replace(part)
                return part
            except (ValueError, OSError):
                if attempt == 3:
                    raise
                sleep(attempt + 1)
        raise RuntimeError("Range retry failed")

    print(f"{path.name}: {total:,} bytes in {len(spans)} ranges", flush=True)
    with ThreadPoolExecutor(workers) as pool:
        futures = [pool.submit(fetch, span) for span in spans]
        for i, future in enumerate(as_completed(futures), 1):
            future.result()
            if i % 8 == 0 or i == len(spans):
                print(f"{path.name}: {i}/{len(spans)} ranges", flush=True)
    temp = path.with_suffix(path.suffix + ".assembled")
    whole = hashlib.sha256()
    with temp.open("wb") as stream:
        for start, _ in spans:
            part = part_dir / f"{start:012}.bin"
            with part.open("rb") as source:
                for data in iter(lambda: source.read(1024 * 1024), b""):
                    whole.update(data)
                    stream.write(data)
    if whole.hexdigest() != digest:
        raise ValueError(f"SHA-256 mismatch for {path.name}")
    temp.replace(path)
    for start, _ in spans:
        (part_dir / f"{start:012}.bin").unlink()
    part_dir.rmdir()


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("url")
    p.add_argument("output", type=Path)
    p.add_argument("size", type=int)
    p.add_argument("sha256")
    p.add_argument("--workers", type=int, default=12)
    a = p.parse_args()
    range_download(a.url, a.output, a.size, a.sha256, a.workers)
