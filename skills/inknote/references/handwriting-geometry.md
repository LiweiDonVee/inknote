# Measure handwriting geometry from local scans

Use the owner's reviewed, non-signature writing. Sample more than one document and more than one page position when available. Keep the original PDF read-only and record its hash, page coordinates, theme or task and scan resolution. Treat filenames, scans, transcripts and measured personal settings as private. Include only a generic procedure in a portable Skill.

Render the reference and any replay to the same effective page scale, typically 300 DPI. Record the embedded raster resolution when it differs from the rendering grid. Convert pixels to millimeters with `25.4 / dpi`. Align page boundaries or printed landmarks. Preserve each letter and word at its existing scale in the quantitative crops. A display enlargement should be uniform and labeled.

Use the CLI `inknote --json measure --pdf scan.pdf --regions boxes.json --out measurements.json` or MCP `inknote_measure`. The JSON file uses format `inknote-geometry/1` and contains the exact PDF `source_sha256`, integer `dpi` and a `regions` list. Each region has a unique `id`, one-based `page`, `kind` of `line`, `word` or `glyph`, and `bbox_px` as four top-left raster pixel coordinates. Use an optional `group` to compare neighboring rows on one page and an optional glyph `category` to summarize letter classes. Inspect `at_crop_edge` flags and widen regions where ink was clipped. Use `--threshold` in separate runs to check sensitivity.

## Review the windows before measuring

1. Outline lines and phrases containing only confirmed handwriting. Inspect the crops for printed descenders, grade marks, personal identifiers, and material touching a crop edge. Exclude questionable parts. A threshold alone cannot distinguish handwriting from the printed question.
2. Keep complete prose rows, inline-math rows, and formula derivations labeled separately. Mark the actual grouping by answer and column. Map the prompt's visible left edge and the leftmost ink of its answer. Treat centered examples and neighboring question columns as separate cases.
3. Inspect each word boundary and each selected glyph in context. A blank column is a useful candidate split. Revise incorrect splits manually. Leave a touching glyph group intact when the individual ownership is unclear. Record the count of accepted glyphs and explicit gaps.

## Measure the quantities independently

| Quantity | Measurement |
| --- | --- |
| Apparent stroke thickness | Threshold the ink with the same rule for the paired images. Use about twice the distance to the boundary at stroke ridge pixels, or take transverse profiles of independent straight segments. Remove marks from adjacent lines. Compare per-line medians. Recheck two nearby thresholds and state the sensitivity. |
| Glyph width and height | Measure tight ink bounds of confirmed letters. Report lowercase bodies, ascenders, capitals, dotted letters and descenders separately. Check the same word against the replay as another unit. |
| Letter and word gaps | Measure the blank projection span between visually verified adjacent glyphs or adjacent words. Report the within-word sample separately. Use a distinct touching or overlap flag where the boundaries support that observation. |
| Line pitch | Use the same baseline estimator for two prose rows when enough comparable letters are visible. The vertical distance between ink-box centers is useful for formula rows. Report it as center distance. Record the vertical blank space between the boxes separately. |
| Page layout | Measure the answer's left offset from its printed prompt or assigned answer area, continuation indent, and use of the available width. Review multi-column or crowded portions on a local full-page image. |

Write the sample count, median and middle-half range for each group. Keep page or document summaries so a dense formula-heavy page does not dominate the result. Capture resolution, threshold and paper flattening affect apparent stroke dimensions. Keep pen pressure and physical nib size outside an image-only estimate.

## Locate the reason a generated line looks too short

Replay the exact confirmed text with stable seeds using the [matched-content method](scan-evidence.md#compare-a-real-withheld-page). Mark the same words at native pixel scale on both images. Full span equals the sum of the word spans and the intervening blank spans. Comparing these two contributions identifies whether a short line comes mostly from the words or from the spaces. Use another phrase to check direction before choosing a spacing change. Use genuine lines, rather than replay anchors manually mapped to the genuine page, to describe layout habits.

Keep a local measured-crop sheet, a complete page layout view and machine-readable results with source hashes and coordinates. Record enough context to reproduce a sample without any chat history. Make portable examples with public or synthetic text.
