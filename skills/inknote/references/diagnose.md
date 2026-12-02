# Diagnose a weak handwriting match

Use this route when a writer says a generated result feels less like their writing than another example. Use their own authorized non-signature samples and a complete original PDF held out of fitting. All input, transcripts, profiles, and proof images stay local.

## Check the run that was actually shown

Run `diagnose` first with the actual output folder and the profile used by that output. Include the held-out PDF when preparing the comparison. The same arguments are available through `inknote_diagnose`.

~~~powershell
& $ink --json diagnose --run 'sample-run' --profile 'sample-profile/profile.json' --reference 'held-out.pdf' --out 'diagnosis-audit'
~~~

Read `report.json`. Check the backend, tool version, scope, seed, and render modes. `profile_status=verified` means the selected profile matches the fingerprint in `run.json`. A scope such as `public-nist` or `font-only` identifies a public or generic example. `evidence.profile_geometry` reports the size and spacing settings in the chosen profile. In the result, `holdout=different_source_hash` means the original PDF's byte hash differs from all recorded reference sources. Use the actual original held-out PDF and keep its document split when making crops.

For PenGPT, read `evidence.fit` for the proof's accepted word count, IDs, matched approved transcriptions, trace coverage, precision and rejections. Inspect the original approved crops for cut strokes, print, or atypical writing. Use the stored trace flags and scores to find questionable words. `trace_review_status` checks IDs against the proof. The trace-review file itself is a local QC record. The profile fingerprint binds the profile, and the profile in turn binds the recorded style vector and fit proof by their hashes. Eruku uses a reference strip. The font backend supplies a generic lettering comparison.

A missing or unmatched artifact appears in the report. Recover the profile or fit folder of the actual run before attributing differences to a writer. Use fewer, clean and representative English words before adding more of a poorly cropped sample. Review the words that passed, especially the letter shapes and joins the writer considers distinctive.

## Prepare a reviewed same-text pair

1. Choose a complete readable English line from the withheld PDF. Transcribe the visible line. Render that exact text with the same local profile. For repeated tests keep seed, backend, DPI and template fixed. Use the one-based array position of the corresponding `kind="ink"` entry in the generated `run.json` `lines` array. The comparison accepts a single rendered row per entry, so review a shorter complete line if wrapping splits the text.
2. Open the held-out page rasterized at the `run.json` DPI and the original generated page PNG. Read both sides independently. A spelling, punctuation or missing-word difference is a content issue to resolve before using width differences. Copy the run and reference hashes from `diagnosis-audit/report.json`. Copy the generated page's hash from `generated_pages`.
3. In a new JSON file, record `reference_page`, `run_line`, and both sides. On each page mark a line box and one box per visible word in left-to-right order. Attach punctuation to its word. Use top-left `[left, top, right, bottom]` pixel boxes at that DPI. Leave enough white margin to see ascenders, descenders and punctuation. Exclude adjacent lines, print and name or ID fields. Keep the same written word boundaries for both sides.

~~~json
{
  "format": "inknote-diagnosis-review/1",
  "dpi": 300,
  "reference_sha256": "COPY THE ORIGINAL PDF HASH FROM THE AUDIT",
  "run_sha256": "COPY THE RUN MANIFEST HASH FROM THE AUDIT",
  "pairs": [
    {
      "id": "line-1",
      "reference_page": 1,
      "run_line": 1,
      "reference": {
        "text": "A clear note.",
        "line_px": [48, 159, 532, 271],
        "words_px": [[61, 168, 100, 229], [134, 168, 291, 230], [322, 167, 466, 230]]
      },
      "generated": {
        "text": "A clear note.",
        "page_sha256": "COPY THE MAPPED OUTPUT PAGE PNG HASH",
        "line_px": [50, 167, 468, 274],
        "words_px": [[64, 174, 101, 238], [115, 174, 274, 239], [289, 174, 435, 238]]
      }
    }
  ]
}
~~~

The coordinates above illustrate the fields. Mark the actual boxes on your images. For a baseline analysis add reviewed `baseline_px` points to either side using the [geometry procedure](handwriting-geometry.md#measure-baseline-angle-and-line-to-line-stagger). Use the same optional `group` on multiple pairs that belong to one answer or column, to report their line pitch, clearance and left stagger. Omit formulas from a prose pair. Inspect formula appearance and placement through the worksheet route.

~~~powershell
& $ink --json diagnose --run 'sample-run' --profile 'sample-profile/profile.json' --reference 'held-out.pdf' --review 'review.json' --out 'diagnosis-comparison'
~~~

## Read the result

- Open the full-line and individual-word crops in `comparison-*.png`. Each panel preserves the pixels at print scale. Confirm the line and word boxes visually. A `review_word_and_line_boxes` focus calls for a closer look at crop edges and ink outside the measured word extent.
- Read `generated_minus_reference` in millimeters. The tool reports the changes in total word ink width, total signed gap width, and line span. Word and gap changes can cancel in the final span. A single-word pair reports no median gap. The suggested focus is based on measured spans and uses a two-pixel comparison tolerance.
- If the words look similar in isolation, use the signed gap and line measures to tune spacing and layout. Change a setting at a time and replay the same text and seed. Use the [worksheet rhythm and scan controls](worksheet.md#vary-the-writing-rhythm) for whole-page placement. Compare the assembled pages using the same print scale.
- If individual letters, joins or endings differ consistently, inspect the accepted crops, transcription and trace QC first. Refit with representative approved words and rerun the same holdout. Use a controlled backend comparison on the same words if the distinctive shapes still differ. Read any fallback or content warnings alongside the result.

The tool checks file binding and compares reviewed ink geometry. Visual review of the matching words, especially their joins and distinctive letter forms, is the check for resemblance. The transcriptions in the review come from a human reading the displayed pixels.

## Reproduce with the synthetic fixture

Use the installed kit's Python. `examples/make_diagnosis_demo.py` writes the images, profile, run and completed review for a spacing-only test. The left and right word textures are identical and the spacing is narrower on the generated side.

~~~powershell
& '.\.venv\Scripts\python.exe' -I -B '.\examples\make_diagnosis_demo.py' --out 'diagnosis-demo'
& $ink --json diagnose --run 'diagnosis-demo/run' --profile 'diagnosis-demo/profile.json' --reference 'diagnosis-demo/reference.pdf' --review 'diagnosis-demo/review.json' --out 'diagnosis-demo-result'
~~~
