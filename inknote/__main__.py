import argparse
from contextlib import redirect_stdout
import json
import os
from pathlib import Path
import subprocess
import sys
from typing import get_args

from .common import DEFAULT_MATH_STYLE, MATH_STYLE_HELP, MathStyle, block_network, offline_env, read_json, sha256, write_json
from . import __version__
from .ink_finish import INK_FINISHES
from .runtime import defaults, doctor


def run_worker(module, args):
    subprocess.run([sys.executable, "-m", module, *map(str, args)], cwd=Path(__file__).resolve().parents[1],
                   env=offline_env(), stdout=sys.stderr, check=True)


def assemble_pen(cache, out, device, dataset=None, review=None, proof=None):
    from .dataset import load_dataset
    from .pen_adapter import check_proof
    from .references import PROFILE, build_reference, reference_from_review

    out = out.resolve()
    if (out / "profile.json").exists():
        raise ValueError("Use an empty output directory for a new fitted profile")
    out.mkdir(parents=True, exist_ok=True)
    if dataset:
        if not proof:
            raise ValueError("Personal PenGPT fitting requires --public-proof")
        check_proof(proof.resolve())
        refs, dpi = reference_from_review(dataset, review)
        write_json(out / "reviewed-words.json", refs)
        run_worker("inknote.pen_adapter", ["--cache", cache, "--out", out, "--device", device,
                   "--public-proof", proof.resolve(), "--manifest", out / "reviewed-words.json"])
        scope = "personal-reviewed"
    else:
        if (out / "proof.json").exists():
            check_proof(out)
        else:
            run_worker("inknote.pen_adapter", ["--cache", cache, "--out", out, "--device", device, "--public"])
        dpi, scope = None, "public-nist"
        refs = read_json(out / "public-reviewed.json")
    result = read_json(out / "proof.json")
    used = set(result["used_ids"])
    ref = build_reference([r for r in refs if r["id"] in used], out, dpi=dpi, allow_transcriptions=False)
    if dataset:
        _, data = load_dataset(dataset)
        ref["print_screen"] = data["print_screen"]
    profile = dict(format=PROFILE, scope=scope, reference=ref,
                   pengpt=dict(path="style.npy", sha256=sha256(out / "style.npy"), revision=result["revision"],
                               offline_proof_sha256=sha256(out / "proof.json")))
    write_json(out / "profile.json", profile)
    return profile


def eruku_public_profile(cache, dest):
    from .pen_adapter import public_selection
    from .references import PROFILE, build_reference

    if (dest / "profile.json").exists():
        return dest / "profile.json"
    refs = public_selection(cache, dest / "reference-words")[:5]
    profile = dict(format=PROFILE, scope="public-nist", reference=build_reference(refs, dest), pengpt=None)
    write_json(dest / "profile.json", profile)
    return dest / "profile.json"


def eruku_proof(run_dir):
    from .eruku_worker import REV
    run = read_json(run_dir / "run.json")
    data = run.get("renderer", {})
    if run.get("scope") != "public-nist" or run.get("backend") != "eruku" or data.get("revision") != REV or data.get("offline_probe") != "dns-and-connect-denied":
        raise ValueError("Eruku public smoke proof is invalid")
    if not any(row["kind"] == "ink" and not row["warning"] for row in run["lines"]) or not (run_dir / run["pdf"]).is_file():
        raise ValueError("Eruku public smoke proof contains no successful image and PDF")


def font_path():
    return Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / "segoepr.ttf"


def main():
    parser = argparse.ArgumentParser(prog="inknote", description="Offline personal handwriting and A4 note generation")
    parser.add_argument("--version", action="version", version=f"inknote {__version__}")
    parser.add_argument("--json", action="store_true", help="Print one result object. Supply this flag before the command.")
    default_cache, default_eruku = defaults()
    commands = parser.add_subparsers(dest="command", required=True)
    a = commands.add_parser("doctor", help="Locate the runtime and inspect the presence of pinned model files")
    a.add_argument("--cache", type=Path, default=default_cache)
    a.add_argument("--eruku-python", type=Path, default=default_eruku)
    a = commands.add_parser("audit", help="Read PDF scans and write private crop audit sheets")
    a.add_argument("--input", type=Path, required=True)
    a.add_argument("--out", type=Path, required=True)
    a.add_argument("--holdout", help="Whole-document ID or filename; default the last unique sorted file")
    a.add_argument("--dpi", type=int, default=220)
    a.add_argument("--cache", type=Path, default=default_cache)
    a.add_argument("--device", choices=["cuda", "cpu"], default="cuda")
    a.add_argument("--verify-visual", action="store_true", help="Use the optional local image classifier to resolve ambiguous lines and words")
    a = commands.add_parser("annotate", help="Add pixel rectangles from a manual JSON to an audit")
    a.add_argument("--dataset", type=Path, required=True)
    a.add_argument("--boxes", type=Path, required=True)
    a.add_argument("--out-review", type=Path)
    a = commands.add_parser("coverage", help="Count explicitly reviewed English characters and drafts separately")
    a.add_argument("--dataset", type=Path, required=True)
    a.add_argument("--review", type=Path)
    a.add_argument("--out", type=Path, required=True)
    a = commands.add_parser("measure", help="Measure the geometry of manually reviewed handwriting regions")
    a.add_argument("--pdf", type=Path, required=True)
    a.add_argument("--regions", type=Path, required=True, help="Reviewed pixel rectangles in a geometry JSON file")
    a.add_argument("--out", type=Path, required=True)
    a.add_argument("--threshold", type=int, default=140)
    a = commands.add_parser("diagnose", help="Verify a handwriting run and compare reviewed same-text lines")
    a.add_argument("--run", type=Path, required=True, help="Local render or worksheet directory")
    a.add_argument("--profile", type=Path, help="The profile JSON used by this run")
    a.add_argument("--reference", type=Path, help="Original genuine PDF reserved from fitting")
    a.add_argument("--review", type=Path, help="Confirmed visible text and paired word boxes")
    a.add_argument("--out", type=Path, required=True)
    a.add_argument("--threshold", type=int, default=140)
    a = commands.add_parser("shortlist", help="Prepare a local, small manual review sheet and CSV")
    a.add_argument("--dataset", type=Path, required=True)
    a.add_argument("--out", type=Path, required=True)
    a.add_argument("--amount", type=int, default=18)
    a = commands.add_parser("holdout", help="Build the genuine held-out comparison sheet")
    a.add_argument("--dataset", type=Path, required=True)
    a.add_argument("--review", type=Path)
    a.add_argument("--out", type=Path, required=True)
    a = commands.add_parser("public-check", help="Exercise a backend with the upstream public-domain NIST photo")
    a.add_argument("--backend", choices=["pengpt", "eruku"], default="pengpt")
    a.add_argument("--profile", type=Path, help="Existing public PenGPT profile for a common reference")
    a.add_argument("--out", type=Path, required=True)
    a = commands.add_parser("fit", help="Fit approved training words or prepare an Eruku image reference")
    a.add_argument("--dataset", type=Path, required=True)
    a.add_argument("--review", type=Path)
    a.add_argument("--backend", choices=["pengpt", "eruku"], default="pengpt")
    a.add_argument("--public-proof", type=Path, required=True)
    a.add_argument("--image-only-shortlist", type=Path, help="Eruku only, explicitly allow a draft-free reference from print-screened crops")
    a.add_argument("--out", type=Path, required=True)
    a = commands.add_parser("render", help="Render UTF-8 English text and math to A4")
    a.add_argument("--backend", choices=["pengpt", "eruku", "font"], default="pengpt")
    a.add_argument("--profile", type=Path, required=True)
    a.add_argument("--text-file", type=Path, required=True)
    a.add_argument("--seed", type=int, default=27)
    a.add_argument("--out", type=Path, required=True)
    a.add_argument("--dpi", type=int, default=300)
    a.add_argument("--font", type=Path, default=font_path())
    a.add_argument("--eruku-proof", type=Path)
    a.add_argument("--keep-failures", action="store_true", help="Show failed rows and let evaluate count them")
    a = commands.add_parser("worksheet", help="Place independently generated lines in mapped PDF blanks")
    a.add_argument("--template", type=Path, required=True, help="Read-only original PDF")
    a.add_argument("--layout", type=Path, required=True, help="JSON map of source lines to blank rectangles")
    a.add_argument("--profile", type=Path, required=True)
    a.add_argument("--text-file", type=Path, required=True)
    a.add_argument("--out", type=Path, required=True)
    a.add_argument("--cache", type=Path, default=default_cache)
    a.add_argument("--seed", type=int, default=27)
    a.add_argument("--dpi", type=int, default=300)
    a.add_argument("--ink-finish", choices=INK_FINISHES, default="clean",
                   help="Choose a worksheet ink finish, including the dark high-contrast scan option")
    a.add_argument("--rhythm", choices=["default", "natural"], default="default",
                   help="Apply seeded baseline curves and staggered groups within the reviewed blanks")
    a.add_argument("--pdf-mode", choices=["overlay", "image-only"], default="overlay",
                   help="Embed each complete page as a single lossless image for image-only output")
    a = commands.add_parser("evaluate", help="Compute local OCR CER and create a blinded sheet")
    a.add_argument("--run", type=Path, action="append", required=True, help="One or more rendered run directories")
    a.add_argument("--out", type=Path, required=True)
    a.add_argument("--ocr", choices=["rapidocr", "trocr"], default="rapidocr")
    a.add_argument("--seed", type=int, default=27)
    a.add_argument("--dataset", type=Path)
    a.add_argument("--holdout-review", type=Path)

    for name in ("public-check", "fit", "render", "evaluate"):
        commands.choices[name].add_argument("--cache", type=Path, default=default_cache)
        commands.choices[name].add_argument("--device", choices=["cuda", "cpu"], default="cuda")
    for name in ("public-check", "render"):
        commands.choices[name].add_argument("--eruku-python", type=Path, default=default_eruku)
        commands.choices[name].add_argument("--cfg", type=float, default=1.0)
    for name in ("render", "worksheet"):
        commands.choices[name].add_argument("--math-style", choices=get_args(MathStyle), default=DEFAULT_MATH_STYLE,
                                            help=MATH_STYLE_HELP)
        commands.choices[name].add_argument("--math-glyphs", type=Path, help="Optional locally reviewed glyphs for matched math")

    args = parser.parse_args()
    block_network(worker=False)
    try:
        if args.json:
            with redirect_stdout(sys.stderr):
                result = execute(args)
            print(json.dumps(dict(ok=True, command=args.command, result=result), allow_nan=False))
        else:
            execute(args)
    except (ValueError, RuntimeError, OSError, subprocess.CalledProcessError) as exc:
        if args.json:
            print(json.dumps(dict(ok=False, command=args.command, error=str(exc))))
            raise SystemExit(2) from None
        parser.exit(2, f"inknote: {exc}\n")


def execute(a):
    if a.command == "doctor":
        result = doctor(a.cache, a.eruku_python)
        if not a.json:
            print(json.dumps(result, indent=2))
        return result
    if a.command == "measure":
        from .geometry import measure

        result = measure(a.pdf, a.regions, a.out, threshold=a.threshold)
        print(f"{len(result['regions'])} reviewed regions and {len(result['pairs'])} adjacent pairs at {result['dpi']} DPI")
        return dict(measurements=artifact(a.out), dpi=result["dpi"], regions=len(result["regions"]),
                    pairs=len(result["pairs"]), summary=result["summary"])
    if a.command == "diagnose":
        from .diagnostics import diagnose

        result = diagnose(a.run, a.out, profile=a.profile, reference=a.reference, review=a.review,
                          threshold=a.threshold)
        comparison, evidence = result["comparison"], result["evidence"]
        print(f"Profile {evidence['profile_status']}. Comparison {comparison['status']}.")
        return dict(report=artifact(a.out, "report.json"), backend=result["run"]["backend"],
                    scope=result["run"]["scope"], profile_status=evidence["profile_status"],
                    fit_status=evidence["fit"]["status"], accepted_words=evidence["fit"].get("accepted_word_count"),
                    holdout=evidence["holdout"], comparison_status=comparison["status"],
                    reason=comparison.get("reason"),
                    comparisons=[artifact(a.out, pair["comparison"]) for pair in comparison.get("pairs", [])])
    if a.command == "worksheet":
        from .worksheet import worksheet

        if not 120 <= a.dpi <= 600:
            raise ValueError("Print resolution must be 120 to 600 DPI")
        result = worksheet(a.template.resolve(), a.layout.resolve(), a.text_file.resolve(),
                           a.profile.resolve(), a.cache.resolve(), a.out.resolve(), seed=a.seed, dpi=a.dpi,
                           math_style=a.math_style, math_glyphs=a.math_glyphs, ink_finish=a.ink_finish,
                           rhythm=a.rhythm, pdf_mode=a.pdf_mode)
        print(f"{len(result['pages'])} original-size pages, {len(result['lines'])} placed rows, {result['elapsed_seconds']:.2f}s")
        return dict(backend=result["backend"], scope=result["scope"], dpi=result["dpi"],
                    ink_finish=result["ink_finish"], rhythm=result["rhythm"], pdf_mode=result["pdf_mode"],
                    math_style=result["math_style"], math_fallbacks=sum(bool(row.get("math_fallback")) for row in result["lines"]),
                    pages=len(result["pages"]), rows=len(result["lines"]), pdf=artifact(a.out, result["pdf"]),
                    png=[artifact(a.out, p) for p in result["png"]], svg=[artifact(a.out, p) for p in result["svg"]],
                    source=artifact(a.out, "source.txt"), layout=artifact(a.out, "layout.json"),
                    manifest=artifact(a.out, "run.json"))
    if a.command in {"audit", "annotate", "shortlist", "coverage", "holdout"}:
        from .dataset import audit, coverage, load_dataset, load_review, manual_boxes
        from .references import holdout_contact, shortlist
        if a.command == "audit":
            if not 120 <= a.dpi <= 400:
                raise ValueError("Audit resolution must be 120 to 400 DPI")
            result = audit(a.input, a.out, dpi=a.dpi, holdout=a.holdout, cache=a.cache, device=a.device, visual=a.verify_visual)
            print(f"{result['documents']} unique PDFs, {result['pages']} pages, {sum(result['candidates'].values())} pending crops")
            return dict(dataset=artifact(a.out, "dataset.json"), review=artifact(a.out, "review.csv"),
                        coverage=artifact(a.out, "coverage.json"), regions=artifact(a.out, "print-regions.csv"),
                        before_after_pdf=artifact(a.out, "contact/before-after.pdf"), ink_pdf=artifact(a.out, "contact/masked-pages.pdf"),
                        documents=result["documents"], pages=result["pages"], candidates=result["candidates"])
        elif a.command == "annotate":
            root, _ = load_dataset(a.dataset)
            review_path = a.out_review or root / "review.csv"
            manual_boxes(a.dataset, a.boxes, review_path)
            return dict(dataset=artifact(root, "dataset.json"), review=artifact(review_path))
        elif a.command == "shortlist":
            count = len(shortlist(a.dataset, a.out, a.amount))
            print(f"{count} word candidates awaiting human review")
            return dict(review=artifact(a.out, "priority-review.csv"), context_pdf=artifact(a.out, "priority-context.pdf"),
                        ids=artifact(a.out, "priority-ids.json"), candidates=count)
        elif a.command == "holdout":
            count = holdout_contact(a.dataset, a.out, a.review)
            print(f"{count} reference lines or candidates")
            return dict(review=artifact(a.out, "holdout-review.csv"), items=count,
                        contact_pdf=artifact(a.out, "holdout-original.pdf") if count else None)
        else:
            root, data = load_dataset(a.dataset)
            result = coverage(data, load_review(root, data, a.review))
            write_json(a.out, result)
            return dict(coverage=artifact(a.out), approved={key: value["approved"] for key, value in result["splits"].items()})

    cache, device = a.cache.resolve(), a.device
    if a.command == "fit":
        if a.backend == "pengpt":
            if a.image_only_shortlist:
                raise ValueError("PenGPT only accepts human-approved transcriptions")
            profile = assemble_pen(cache, a.out, device, a.dataset, a.review, a.public_proof)
        else:
            from .references import private_eruku_reference
            eruku_proof(a.public_proof)
            if bool(a.review) == bool(a.image_only_shortlist):
                raise ValueError("Set either --review for approved words or --image-only-shortlist for draft-free reference images")
            profile = private_eruku_reference(a.dataset, a.image_only_shortlist, a.out.resolve(), approved_review=a.review)
        print(f"Profile saved in {a.out}")
        return dict(profile=artifact(a.out, "profile.json"), scope=profile["scope"], reference_count=len(profile["reference"]["refs"]))

    if a.command == "evaluate":
        from .evaluation import evaluate
        evaluate(a.run, a.out, a.seed, a.ocr, cache, device, a.dataset, a.holdout_review)
        return dict(metrics=artifact(a.out, "metrics.json"), cases=artifact(a.out, "cases.json"),
                    blind_pdf=artifact(a.out, "blind.pdf"), blind_key=artifact(a.out, "blind-key.json"))

    from .rendering import render

    if a.command == "public-check":
        if a.backend == "pengpt":
            profile = assemble_pen(cache, a.out, device)
            return dict(profile=artifact(a.out, "profile.json"), proof=artifact(a.out, "proof.json"),
                        reference_count=len(profile["reference"]["refs"]))
        profile_path = a.profile.resolve() if a.profile else eruku_public_profile(cache, a.out.resolve() / "public-reference")
        if read_json(profile_path)["scope"] != "public-nist":
            raise ValueError("The Eruku public check uses only the public NIST profile")
        a.out.mkdir(parents=True, exist_ok=True)
        source = a.out / "public-smoke-text.txt"
        source.write_text("A yellow notebook waits by the door.\n", encoding="utf-8")
        result = render(profile_path, source, cache, a.out, method="eruku", seed=27, dpi=300,
                        eruku_python=a.eruku_python, device=device, cfg=a.cfg)
        eruku_proof(a.out)
        return render_receipt(a.out, result)

    if not 120 <= a.dpi <= 600:
        raise ValueError("Print resolution must be 120 to 600 DPI")
    if a.backend == "eruku" and read_json(a.profile)["scope"] != "public-nist":
        if not a.eruku_proof:
            raise ValueError("Private Eruku render requires --eruku-proof")
        eruku_proof(a.eruku_proof)
    result = render(a.profile.resolve(), a.text_file.resolve(), cache, a.out.resolve(), method=a.backend, seed=a.seed, dpi=a.dpi,
                    font=a.font, eruku_python=a.eruku_python, device=device, cfg=a.cfg, continue_failures=a.keep_failures,
                    math_style=a.math_style, math_glyphs=a.math_glyphs)
    print(f"{len(result['pages'])} A4 page(s), {len(result['lines'])} rows, {result['elapsed_seconds']:.2f}s, {result['dpi']} DPI")
    return render_receipt(a.out, result)


def artifact(path, name=None):
    return str((path / name if name else path).resolve())


def render_receipt(out, result):
    return dict(backend=result["backend"], scope=result["scope"], pages=len(result["pages"]), dpi=result["dpi"],
                math_style=result["math_style"], math_fallbacks=sum(bool(row.get("math_fallback")) for row in result["lines"]),
                warnings=sum(bool(row["warning"]) for row in result["lines"]), pdf=artifact(out, result["pdf"]),
                png=[artifact(out, name) for name in result["png"]], svg=[artifact(out, name) for name in result["svg"]],
                source=artifact(out, result["source"]), manifest=artifact(out, "run.json"))


if __name__ == "__main__":
    main()
