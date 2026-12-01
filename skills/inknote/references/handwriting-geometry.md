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

## Measure baseline angle and line-to-line stagger

Register each page using its edges or printed landmarks. Use physical coordinates with x increasing right and y increasing down. Record the reference for page alignment so a scan rotation does not get counted as handwriting tilt. Mark the baseline contact of comparable letter bodies. Leave descenders, punctuation, dot marks and formula rules out of the prose anchors. Use at least six anchors across most of a row for a useful straight-line fit. Mark the same letters in a same-content replay.

1. **Whole-line angle.** Fit `y = a + b*x` to the anchor points. A practical robust fit uses the median slope of pairs separated by at least 5 mm, followed by the median intercept. Report `atan(-b)` in degrees, with upward to the right positive. Report the supported length and anchor count. An SVG `rotation_deg` in the worksheet manifest is an applied transform in y-down coordinates. Positive values of that transform tilt downward to the right.
2. **Local angle and undulation.** Evaluate a moving local fit at evenly spaced x positions. For example, fit a quadratic in a 30 mm window with at least five anchors and support on both sides of the center. At each supported center, subtract the whole-line fit from the local fitted height. Report P90 minus P10 of those residuals in millimeters. Compute the signed local tangent angle from the derivative and subtract the whole-line angle. Keep its P10 and P90 in degrees. Record window width, step, and supported span. Short rows can have a whole-line angle alone.
3. **Letter slant.** For discernible stems of the same letter class, measure from the upward normal of the local baseline to the direction from the stem base to its top. Count leaning right as positive. Record letter class and usable stem count. A straight baseline can support slanted letters.
4. **Spacing and stagger between rows.** Measure adjacent rows within the same answer or column. Compare baseline heights at shared x positions for prose pitch. Use ink-box center distance for formula rows and name that estimator. In equally sized windows with ink from both rows, measure the lower row's top edge minus the upper row's bottom edge. Report median and P10 of this vertical clearance, along with the number of usable windows. Inspect small or negative gaps on the image. For stagger, subtract the upper row's starting x from the lower row's starting x in millimeters. Track continuation indents from the first row of the paragraph as well. Compare like starts, such as first prose words or aligned equations.

Keep the distributions for continuation rows, subpart starts and formula groups visible in the local report. Summarize per row and per page so a long, densely annotated line has a comparable weight to other rows. Baseline deflection is sensitive to the anchor selection and window size. Use identical definitions for a reference and replay. Record the renderer's requested parameters, the measured reference and the measured output as distinct fields.

### Run the reviewed landmarks through the CLI or MCP

Add `baseline_px` to a `line` region in the existing `inknote-geometry/1` file. It is an array of absolute `[x, y]` pixel pairs inside the region, ordered by increasing x. An optional `stems_px` array holds `[[base_x, base_y], [top_x, top_y]]` pairs on that line. Use the same `group` for adjacent rows within an answer or column.

~~~json
{"id":"row-a","kind":"line","page":1,"group":"answer","bbox_px":[80,90,620,190],"baseline_px":[[110,156],[185,154],[260,151],[335,152],[410,153],[485,149]],"stems_px":[[[260,151],[266,121]]]}
~~~

Run `measure` or `inknote_measure` with the annotated file as usual. The result adds a `baseline` object to each anchored row, reporting signed tilt, supported windows, undulation and local tangent spread. With two anchors the fit reports a whole-line angle. With reviewed stems the report counts how many used a local baseline normal. Adjacent rows report `left_shift_mm`, `window_clearance_mm` on 10 mm bands, and `baseline_pitch_mm` when both sets of anchors cover shared x positions. The pitch samples are interpolated from the marked points. Box-only files continue to use the original geometry report.

### Check the measurements with synthetic anchors

For a portable check, use anchors at `x = 0, 4, ..., 120` mm and `y = 32 - tan(1.2°)*x` mm. On a second line add `1.2*((x-60)/60)^2` mm to y. Round the marked points onto a 300 DPI grid, keep the same 30 mm windows, and evaluate centers every 2 mm. The straight row recovers about +1.21° with negligible residual spread. The curved row has the same fitted angle, about 0.54 mm P90–P10 residual spread over the supported centers, and local residual angles with opposite signs at the two ends. The full constructed curve spans 1.2 mm. The windowed percentile spread uses a smaller part of that curve.

To check the other signs, place a 5 mm stem 12° to the right of the local upward normal. Use a pair of synthetic ink rectangles with x ranges of 6–126 and 9–129 mm and y ranges of 27–32 and 36–41 mm. The 300 DPI grid gives about +12° of stem slant, 4.0 mm of clearance and +3.0 mm of start stagger. Try each change alone before combining them in a synthetic page.

## Locate the reason a generated line looks too short

Replay the exact confirmed text with stable seeds using the [matched-content method](scan-evidence.md#compare-a-real-withheld-page). Mark the same words at native pixel scale on both images. Full span equals the sum of the word spans and the intervening blank spans. Comparing these two contributions identifies whether a short line comes mostly from the words or from the spaces. Use another phrase to check direction before choosing a spacing change. Use genuine lines, rather than replay anchors manually mapped to the genuine page, to describe layout habits.

Keep a local measured-crop sheet, a complete page layout view and machine-readable results with source hashes and coordinates. Record enough context to reproduce a sample without any chat history. Make portable examples with public or synthetic text.
