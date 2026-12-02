# Scan-style practice answers in a worksheet PDF

## Inspect the original and choose answer areas

Read the visible PDF pages locally, including plots and math that text extraction can miss. Prepare the worked answers in a UTF-8 file. Follow the original questions for ordering and label subparts where helpful. Use clear empty areas below or beside each question. Reserve original diagrams, printed text, and any name, ID or signature area. Keep the input PDF read-only.

Use PDF points measured from the top-left of the displayed page. Render a page at 72 DPI to measure coordinates approximately one pixel per point, or multiply pixel coordinates by 72 divided by the selected DPI. For a spread of short answers, align the blocks loosely with the left edge of their prompts. Allow extra height for descenders, rotation, fractions and integral bounds. One continuous answer can use several blocks if a figure splits up the blank space.

Each entry maps inclusive, one-based lines of the text file to one answer area. Every nonblank source line needs one placement. Set `template_sha256` to the lowercase SHA-256 of the exact local input PDF. In PowerShell use `(Get-FileHash -Algorithm SHA256 -LiteralPath 'sheet.pdf').Hash.ToLowerInvariant()`.

~~~json
{
  "format": "inknote-worksheet/1",
  "template_sha256": "<sha256 of sheet.pdf>",
  "blocks": [
    {"id": "Q1", "page": 1, "box_pt": [100, 174, 520, 311], "lines": [1, 3]},
    {"id": "Q2", "page": 1, "box_pt": [100, 419, 520, 601], "lines": [5, 8], "ink_scale": 0.9}
  ]
}
~~~

The box is `[left, top, right, bottom]`. Keep its corners inside the displayed page. Optional `ink_scale` changes the fitted English ink size within 0.7–1.2, with a default of 0.87 for worksheet blanks. Use a larger blank when an answer needs more room. Leave paragraph breaks where the reasoning changes. Put each formula on its own `$$...$$` line. Split a long derivation across lines when required by the available width.

## Use independent rows and subtle variation

Choose word breaks before drawing each row. The worksheet command gives each physical English line its own stable seed, checks the stroke width, and reflows at a word boundary if needed. It varies the baseline and left edge by a few points and applies a small rotation per row. Full variation is roughly 0.32–1.18 degrees in either direction, up to 4 points horizontally and 1.25 points vertically. It reduces the variation when the rotated stroke box is tight. Local MathText supplies formula placement. English uses the fitted profile. The layout checks rotated corner bounds, visible original ink and the space between answer rows.

~~~powershell
& $ink --json worksheet --template 'sheet.pdf' --layout 'layout.json' --text-file 'answers.txt' --profile 'local-profile/profile.json' --math-style matched --seed 27 --out 'on-worksheet'
~~~

For a connected MCP host call `inknote_worksheet` with the same local inputs and `math_style="matched"`. The worksheet route uses a fitted PenGPT profile. Open `worksheet.pdf` and the 300 DPI page PNGs. The SVGs contain transparent answer layers. The manifest records source line, seed, angle, anchor and rotated bounds for each placed row. The PDF, PNGs and SVGs carry a visible generated-practice label and identify the math style. An individual formula is marked `TYPESET` when it needs the conventional glyphs. Review those entries in `math_fallback`.

Matched math uses the same pen width as the English in each block. It varies individual paths inside their parser bounds and tilts a placed formula by up to 0.47 degrees, with smaller offsets when space is tight. Rule endpoints follow the parser, so the radicand stays under its bar. Enable the optional `--math-glyphs` file when reviewed model-generated character shapes exist for the profile. Each file uses `format="inknote-math-glyphs/1"` and the matching `profile_sha256`. Under `glyphs`, each alphanumeric key holds a list of visually approved variants, each a list of strokes made of top-left normalized `[x,y]` points in 0..1. Use single-character model samples and keep the profile and this file local. In a contact sheet, check `t` versus plus, capital `I` versus `1`, and partial loops or stray strokes at script size. Retain the built-in shapes for ambiguous samples.

### Check handwritten formulas

In 1.5.0rc3, matched math varies the width and finish of long fraction and radical strokes. It also varies small numerals inside their assigned boxes. The formula retains its layout and symbol ranges. Short horizontal strokes use the existing shape. A long radical joins the hook and roof at full stroke width.

Include a test expression with a long fraction, a negative exponent, a subscript, and a radical. For example, render this line with the same profile and seed in each comparison.

~~~text
$$g_1(x)=\frac{x^{-2}+3x^4+1}{2},\qquad h(x)=\sqrt{1+(g_1'(x))^2}$$
~~~

Open the page PNG or PDF at print size, then zoom into the negative sign, small digits, fraction gaps, and the root joint and endpoint. Compare the meaning against the source expression and inspect each `math_style` and `math_fallback` entry in `run.json`. When comparing two runs, hold the source, profile, placement, seed and DPI fixed. Record the renderer version and keep the generated-practice label. Use actual acquisition details for physical scans.


## Apply a subtle scan finish

Use `--ink-finish scan` on `worksheet`, or pass `ink_finish="scan"` to `inknote_worksheet`. For a visual comparison, replay the same template, layout, answers, profile, glyph file and seed in two fresh output directories. Use `--ink-finish clean` in one and `--ink-finish scan` in the other. A fresh synthetic worksheet lets you test the finish without opening any personal scan.

In 1.4.2 the scan mode samples each handwritten row's angle within ±0.28 degrees and checks the rotated box against the available blank. It renders the answer ink at 600 DPI. A correlated field gives the dark gray ink local variation in opacity and spreads a small fraction of the stroke into adjacent samples. A Gaussian sigma of 0.88 sample pixels softens the ink before area resampling to 300 DPI. The worksheet PDF combines the transparent ink layer with the original page and the visible practice label. The PNGs render the composite and the SVG preserves the editable paths with their positions and angles. [Sources and repeatable measurements](scan-evidence.md)

In 1.4.3, `--ink-finish scan-contrast` selects deeper blacks and stronger local variation in stroke width. The corresponding MCP value is `ink_finish="scan-contrast"`. Select the finish using matched 300 DPI crops and adjust the block's `ink_scale` separately when the handwriting height needs to change. [Comparison procedure](scan-evidence.md#compare-a-real-withheld-page)

Read `ink_finish` and `ink_finish_params` in `run.json`. Compare at normal page size for contrast and spacing, then zoom in to inspect negative signs, subscripts, fraction rules and the joint between a radical and its bar. When tuning strength, compare at least two candidates on the same exercise with the same seed and hold placement fixed across candidates. Choose the weaker finish when more softening makes the smallest signs hazy. Check that the print and practice label remain readable. Repeating the same settings and seed in one environment should produce the same page pixels. Keep the base PDF, source, layout and manifest together for replay. Record any change in finish parameters in both this reference and the run manifest.

## Vary the writing rhythm

When a whole-page comparison looks too regular, start with the reviewed SVG rows and their placement manifest. Use the same wording, profile, word gaps, seed and ink finish for the comparison. Choose adjustments using the [baseline and stagger measurements](handwriting-geometry.md#measure-baseline-angle-and-line-to-line-stagger) from reviewed local writing when available.

- **Within an English row.** Tune the whole-row tilt and the local baseline separately. Apply a gently changing, seeded vertical displacement as a function of horizontal position across the row. It should vary over several words and follow connected strokes. Hold the word layout and letter scale steady while looking at this effect. Carry a structured formula as a unit so its operators, limits and scripts retain their relationship.
- **Across rows.** Group linked reasoning steps. Use tighter gaps for wrapped sentences and related equations, and longer pauses before a subpart or change of approach. Shift the starting x of some groups and indent selected continuations. Let equations from the same calculation share a loose alignment. For a first labeled preview, example settings are 0.7 to 1.4 mm peak-to-peak deflection on long English rows, roughly 1 to 2 mm of clearance within a group, and 4 to 7 mm before a subpart where space permits. These are trial layout settings.
- **Fit and verify.** Use the full transformed ink bounds when budgeting vertical room and checking answer areas, prompt ink, neighboring rows and labels. Shorten the extra pauses and reduce the horizontal shift or baseline variation where space is tight. Record the applied values and fit adjustments. Compare the whole page for the rhythm of groups and zoom into long lines, tight rows, subscripts and fraction rules. Recheck the same angle and spacing measures on the exported raster.

Select `--rhythm natural` in the worksheet command or `rhythm="natural"` in MCP. The renderer samples each row once, applies a seeded curve to English stroke coordinates, and fits the complete block before using the new layout. If the blank is tight it reduces variation or uses the original placement. Check each row's `rhythm` entry in `run.json` for the applied choice.

## Export a PDF made of page images

Use `--pdf-mode image-only` or MCP `pdf_mode="image-only"` to place one full-page RGB raster in each PDF page. The same raster is exported as `page-*.png`.

~~~powershell
& $ink --json worksheet --template 'sheet.pdf' --layout 'layout.json' --text-file 'answers.txt' --profile 'local-profile/profile.json' --math-style matched --ink-finish scan-contrast --rhythm natural --pdf-mode image-only --seed 27 --out 'rhythm-worksheet'
~~~

Export reopens the PDF, checks the single-image page structure and compares the embedded pixels to the page PNGs. Review the PNG at the print scale to see the original figures, handwriting and generated-practice label.

## Check the rendered copy

Look at every page for legibility, alignment with the prompts, room around figures, and sensible variation between adjacent lines. Verify that the original text, tables and drawings are still visible. Check symbols, indices and limits visually and compare the answers to the source text. For scripted checks, compare original and result pixels outside answer and label areas at the same scale. OCR can help review generated English. Formula correctness requires checking the formulas themselves.

Use failures with a page, block and source line to revise the rectangle or reflow a long answer. Rerender into a new output folder and check the PDF again. Keep the original hash and the source text with the run manifest for repeatable local generation.
