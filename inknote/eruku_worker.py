"""Run only the hash-pinned, reviewed Eruku code in a separate offline process."""

import argparse
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import sys
from time import perf_counter
from types import ModuleType

from .common import ENGLISH, block_network, read_json, sha256, write_json


REV = "13f4f7501f0f1d7270da08fded134c57d3635705"
ASSETS = {
    "eruku/modeling_eruku.py": "76e0e1903db849b3bc599431a21bcdd56728d8b1e1a22f72fbdae512da951793",
    "eruku/configuration_eruku.py": "4a3c52d0cc5fba2f1ba3795317161e42bf1de02558ddd8ded6ff902f67176068",
    "eruku/config.json": "d114524dd1a1db0b32edd7165bf48aea1f51f6b0da1b69de9ddccb0b86f6466e",
    "eruku/pytorch_model.bin": "8797234c03ff150a165aa219516548f0ba62296c3e717dd6cb2ee828b73b6d51",
    "emuru_vae/config.json": "ebd6be01f112565617ef153f00bdb0780d62dba4f400c80c82f22f14b88ca379",
    "emuru_vae/diffusion_pytorch_model.safetensors": "7ed9e7d295f222c2b1ec2fc7dc1b77f4171f45ca8db9eade82b88f2196561887",
    "t5-large/config.json": "3ae9083d31e82430ac5ffaf87af48e4a39758c8911d33837b0d01d423fc50eeb",
    "byt5-small/config.json": "7845fb21b320f3fa05392ce151143502cf08729c8c89732da3293615885d3e83",
    "byt5-small/tokenizer_config.json": "3b791189b080dc37ab27ebd5cba352720ff150146217f93da1612ee8f41a846e",
    "byt5-small/special_tokens_map.json": "bda1d200ddf8b187ed2f2ff89a69c540e1bfde26993b762d534c20d82bfc8ec8",
}


def model_from_cache(cache, device):
    import torch
    from packaging.version import Version

    if Version(torch.__version__) < Version("2.6.0"):
        raise RuntimeError("Eruku checkpoint requires a PyTorch release with the weights-only loading fix (>= 2.6).")
    for path, digest in ASSETS.items():
        asset = cache / path
        if not asset.is_file() or sha256(asset) != digest:
            raise ValueError(f"Missing or modified Eruku asset: {path}")
    if sys.prefix == sys.base_prefix:
        raise RuntimeError("Eruku requires its own Python virtual environment")
    env_config = (Path(sys.prefix) / "pyvenv.cfg").read_text(encoding="utf-8")
    if "include-system-site-packages = true" in env_config.lower():
        raise RuntimeError("Eruku environment must be isolated from system-site packages")
    torch.set_num_threads(4)
    if device == "cuda" and not torch.cuda.is_available():
        raise RuntimeError("Eruku CUDA requested but unavailable in its virtual environment")
    name = "_inknote_eruku_upstream"
    package = ModuleType(name)
    package.__path__ = [str(cache / "eruku")]
    sys.modules[name] = package
    for filename in ("configuration_eruku", "modeling_eruku"):
        spec = spec_from_file_location(f"{name}.{filename}", cache / "eruku" / f"{filename}.py")
        upstream = module_from_spec(spec)
        sys.modules[spec.name] = upstream
        spec.loader.exec_module(upstream)
    config = upstream.ErukuConfig.from_json_file(str(cache / "eruku" / "config.json"))
    config.t5_name_or_path = str(cache / "t5-large")
    config.tokenizer_name_or_path = str(cache / "byt5-small")
    config.vae_name_or_path = str(cache / "emuru_vae")
    # The upstream code imports only the two verified .py files. No dynamic AutoModel or remote code loading.
    model = upstream.ErukuForConditionalGeneration(config)
    path = cache / "eruku" / "pytorch_model.bin"
    state = torch.load(path, weights_only=True, map_location="cpu", mmap=True)
    missing, unexpected = model.load_state_dict(state, strict=False)
    tied = {"T5.encoder.embed_tokens.weight", "T5.decoder.embed_tokens.weight"} if "T5.shared.weight" in state else set()
    if ("T5.shared.weight" in state and isinstance(model.T5.lm_head, torch.nn.Identity)
            and getattr(model.T5.lm_head, "weight", None) is model.T5.shared.weight):
        # Current Transformers may attach the shared weight to the upstream Identity head. It has no forward parameters.
        tied.add("T5.lm_head.weight")
    if set(missing) - tied or unexpected:
        raise RuntimeError(f"Eruku checkpoint keys differ: missing={list(set(missing) - tied)[:16]}, extra={unexpected[:16]}")
    del state
    return model.to(device).eval().requires_grad_(False)


def generate(cache, request, out):
    import contextlib

    from PIL import Image
    import torch

    out.mkdir(parents=True, exist_ok=True)
    cfg, device = float(request.get("cfg", 1.0)), request.get("device", "cuda")
    start = perf_counter()
    model = model_from_cache(cache, device)
    loaded = perf_counter() - start
    if device == "cuda":
        torch.set_float32_matmul_precision("high")
    reference = Path(request["reference"])
    if sha256(reference) != request["reference_sha256"]:
        raise ValueError("Reference changed before Eruku rendering")
    with Image.open(reference) as raw:
        style = raw.convert("RGB")
    last = {}
    original_generate = model.generate

    def capture(**kwargs):
        img, tokens = original_generate(**kwargs)
        last.update(eog=(int(tokens[-1]) == 1), model_output_px=[int(img.shape[-1]), int(img.shape[-2])])
        return img, tokens

    model.generate = capture
    results = []
    for job in request["jobs"]:
        job_id, text, seed = int(job["id"]), job["text"], int(job["seed"])
        if not text.strip() or any(c not in ENGLISH for c in text):
            raise ValueError(f"Invalid render characters in Eruku row {job_id}")
        path = out / f"row-{job_id:03}.png"
        tick = perf_counter()
        try:
            last.clear()
            torch.manual_seed(seed)
            if device == "cuda":
                torch.cuda.manual_seed_all(seed)
            precision = torch.autocast("cuda", dtype=torch.bfloat16) if device == "cuda" else contextlib.nullcontext()
            with torch.inference_mode(), precision:
                image = model.generate_handwriting(style, text, request.get("reference_transcription", ""),
                                                    cfg_scale=cfg, max_new_tokens=min(512, max(64, len(text) * 6 + 32)))
            image.save(path)
            results.append(dict(id=job_id, seconds=perf_counter() - tick, path=path.name, **last))
            print(f"Eruku row {job_id:03} {results[-1]['seconds']:.2f}s, EOG={last.get('eog')}", flush=True)
        except (RuntimeError, ValueError, IndexError) as exc:
            results.append(dict(id=job_id, seconds=perf_counter() - tick, error=f"{type(exc).__name__}: {exc}"))
            print(f"Eruku row {job_id:03} failed ({type(exc).__name__})", flush=True)
    receipt = dict(revision=REV, offline_probe="dns-and-connect-denied", model_load_seconds=loaded, device=device,
                   cfg=cfg, precision="bfloat16 autocast, float32 parameters" if device == "cuda" else "float32",
                   torch_version=torch.__version__, gpu=torch.cuda.get_device_name() if device == "cuda" else None,
                   reference_sha256=request["reference_sha256"], rows=results)
    write_json(out / "worker.json", receipt)
    if not any(r.get("eog") for r in results):
        raise RuntimeError("Eruku did not return a complete image for any requested row; see worker.json")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--cache", type=Path, required=True)
    p.add_argument("--request", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    a = p.parse_args()
    block_network()
    generate(a.cache.resolve(), read_json(a.request), a.out.resolve())


if __name__ == "__main__":
    main()
