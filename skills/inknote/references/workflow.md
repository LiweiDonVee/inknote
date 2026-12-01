# Run Inknote on local files

## Command discovery

The CLI is `inknote`. On Windows the portable bundle has `inknote.cmd`. In PowerShell, set `$ink` to its absolute path if the executable is outside `PATH`. Prefix all non-help commands with `--json` for a machine-readable receipt.

```powershell
$ink = 'C:\Tools\Inknote\inknote.cmd'
& $ink --json doctor
& $ink render --help
```

First-time Windows installation is `setup.ps1` in the tool bundle. `-RenderOnly` installs the light runtime for an existing PenGPT profile. To use both backends and local TrOCR, install with `-Eruku -TrOCR`. `-VerifyVisual` installs the optional local visual checker for ambiguous print. `-Mcp` adds the local stdio adapter. `-ModelCache` and `-SkipModels` reuse a cache. Setup can contact public package and model hosts. Inference uses the pinned local files.

The MCP equivalents are `inknote_<operation>`, with underscores in tool names. List the actual tools in the connected host. The server resolves relative file inputs within its configured workspace and writes into new output directories there. Extra read roots and model paths come from server setup. CLI paths remain relative to the shell working directory.

## Generate with an existing profile

Use ASCII English letters, digits, spaces and `.,!?;:'"-()`. Leave a blank line between paragraphs. For an equation, write a single `$$...$$` line with braces around fraction and root arguments. For example `$$\lim_{x\to 0^-} \frac{\sin x}{x}=1$$`. The tool typesets math, while the writing model receives the English sections.

```powershell
& $ink --json render --profile 'local-profile/profile.json' --text-file 'notes.txt' --seed 27 --out 'generated'
```

Receipts report `pdf`, `png`, `svg`, `source` and `manifest`. Open the page preview locally, check page breaks and equation placement, and keep the generation label. New output directories preserve prior runs. Eruku needs `--backend eruku --eruku-proof public-eruku`. Supply `--eruku-python` if the installation settings lack it. Use `--backend font` for a generic baseline.

Pass `--math-style matched` to draw formulas with the PenGPT reference's pen width and small variations in stroke and bar shape. An optional reviewed `--math-glyphs` file supplies isolated letter and digit samples from the same profile. The built-in single-line signs fill the other supported slots. The formula parser supplies placements, scripts and rules. `--math-style handwritten` selects the Kalam lettering. Bold, calligraphic and other unverified shapes use the conventional output with a visible `TYPESET` label and a reason in `math_fallback`.

To place independently generated lines in a worksheet PDF's blanks, follow [the worksheet layout and scan-style workflow](worksheet.md).

## Turn scans into a reviewed profile

```powershell
& $ink --json audit --input 'private-scans' --out 'private-audit'
& $ink --json shortlist --dataset 'private-audit' --out 'word-review'
& $ink --json holdout --dataset 'private-audit' --out 'heldout'
```

Verify the `before_after_pdf` and `ink_pdf` locally. Scanned print can share color with ink. The audit removes visible PDF text and screens raster residue with a pinned text classifier and templates. `audit --verify-visual` can check ambiguous lines with a second local model. Keep overlaps and unresolved regions out of the automatic reference set and check the shortlist context. `--holdout` takes one document ID or exact filename. By default the last unique sorted PDF is the holdout. Source hashes, page and bounding boxes stay in the manifest.

Point the user at `context_pdf` and `review`. In the matching row, enter the exact word in `transcription` and set `status` to `approved`. Skip clipped or printed words. Save as CSV UTF-8. Keep at least three valid words with usable traces. Six to ten good starting crops leave room for failures. `coverage` counts approved text and separates it from OCR drafts. A targeted extra sample is useful when confirmed characters or clean word counts fall short.

```powershell
& $ink --json coverage --dataset 'private-audit' --review 'word-review/priority-review.csv' --out 'private-coverage.json'
& $ink --json public-check --backend pengpt --out 'public-pen'
& $ink --json fit --backend pengpt --dataset 'private-audit' --review 'word-review/priority-review.csv' --public-proof 'public-pen' --out 'local-profile'
```

Use `annotate` if the automatic rectangles miss a safe word. Each object in the boxes JSON has `doc_id`, one-based `page`, `bbox_px` as `[x0,y0,x1,y1]` in the audit raster, and `kind` as `line`, `word` or `symbol`. Use `--dataset` and `--boxes`. The resulting crop still requires exact human transcription. PenGPT reuses the local InkSight and `hand.fit_style` functions and avoids the upstream cloud transcription entry point.

For Eruku, run `public-check --backend eruku --profile public-pen/profile.json --out public-eruku`. The PenGPT profile's reference strip contains its actual accepted words and can be reused in Eruku. If working without a PenGPT fit, `fit --backend eruku --review words.csv` builds an image reference from reviewed words. `--image-only-shortlist` is an explicit alternative for screened images, labeled pending review and sent without OCR draft text. Use isolated, current PyTorch with the guarded `weights_only` loader and local pinned assets.

## Compare content and style

Render the completed test corpus into separate directories with PenGPT, Eruku and a generic font. For a full comparison use at least 20 unseen sentences and two paragraphs, including repeated characters, digits and uncommon letters. Confirm both models have the same reference crop and source hashes. Use `--keep-failures` for benchmark runs so missed rows are visible and count in the evaluation.

```powershell
& $ink --json evaluate --run 'runs/pen' --run 'runs/eruku' --run 'runs/font' --ocr trocr --seed 27 --dataset 'private-audit' --out 'comparison'
```

Use `metrics.json` for character errors, insertions, omissions and timings. Use `cases.json` and the manual review CSV for failures. Present `blind.pdf` without the method key when asking for visual comparison. Held-out OCR requires reviewed matching transcriptions via `--holdout-review`. If a backend is unavailable, publish results for the backend verified here and record the blocker. Label any generic font or crop-based baseline according to what it actually is.
