# Evidence for the worksheet scan finish

- In a comparison of the same two handwritten pages scanned at 100, 200 and 300 ppi on one HP Officejet Pro 8500, broad letter shape and spacing generally persisted. Bilevel capture often reduced faint connectors, entry and exit strokes, and small marks. Keep continuous gray levels in the answer layer and check small symbols after sampling. [Masson 2012, pp. 42–46](https://journal.asqde.org/articles/186/files/6642fb9710c16.pdf)
- A physical experiment with a simple pen and model porous paper showed that the width of an ink trace depends on writing speed and ink and paper properties. Inknote uses bounded local spread at the stroke edge as a rendering approximation. [Kim et al. 2011](https://softmath.seas.harvard.edu/wp-content/uploads/2019/10/2011-23.pdf)
- The HFID authors scanned volunteer-written formulas in grayscale at 300 dpi. Their published examples show different ink tones and mildly irregular marks, with variation from writing tools, paper and other sources. Use the figure to guide the inspection of formula details. [Liu et al. 2024, §3 and Figure 1](https://jcst.ict.ac.cn/fileup/1000-9000/PDF/JCST-2024-3-8-1987-654.pdf)
- FADGI's 2023 table for general unbound documents lists a three-star SFR50 interval of 40–75% of Nyquist. Use that interval as a reference when choosing the strength of the isolated synthetic edge. A scanner assessment also covers tone response, noise, uniformity and other measurements on a physical target. [FADGI 2023, §3.4 pp. 38–39](https://www.digitizationguidelines.gov/guidelines/FADGITechnicalGuidelinesforDigitizingCulturalHeritageMaterials_ThirdEdition_05092023.pdf)

## Selected settings and measurements

Use the 1.4.2 scan mode for the labeled practice worksheet. At 600 DPI, the opacity field has a spatial smoothing sigma of 4.5 sample pixels and pre-clipping mean 0.945 and standard deviation 0.043. Opacity is clamped to 0.835–1.0. The same field varies how much of a neighboring sample's stroke is deposited, capped at 0.34 with a one-sample reach in the four axial directions. The 0.88-sample-pixel Gaussian and area sampling are applied to the resulting ink. `run.json` records all of these settings.

With the same worksheet, profile, layout, formulas and seed, edge spread alone was mainly visible on enlarged crops. The selected finish also increases visible dark-to-gray variation within strokes. The setting was chosen by inspecting the generated practice replay and a synthetic slanted edge. The publication examples provide qualitative context for the choice.

| 300 DPI synthetic target, seed 27 | 1.4.1 | 1.4.2 |
| --- | ---: | ---: |
| 20–80% edge transition, output pixels | 0.875 | 0.933 |
| Approximate SFR50, % of Nyquist | 72.0 | 69.0 |
| Interior gray values, P10–P90 on white (0–255) | 27–39 | 26–50 |

From the installed kit directory run the probe with its own Python.

~~~powershell
& '.\.venv\Scripts\python.exe' -I -B '.\examples\measure_scan_edge.py'
~~~

The probe passes a 5° synthetic edge through the production ink layer. It estimates the edge-spread curve from opacity samples and the spatial frequency response from the curve's derivative. The interval of interior gray values measures the central 80% of tones over white. These are renderer measurements for one synthetic target. Device-specific calibration and writer similarity require separate samples and measurements.

For worksheet tuning, replay the same inputs and seed in fresh directories. Compare a full page and identical 300 DPI crops. Inspect the left-hand limit's minus sign, small script dots, openings between marks, and fraction and radical rules. Check the original question text and practice label. Compare the base and output pixels outside the answer and label regions. On the local test, the 1.4.2 PDF and PNG rendered identically at 300 DPI, the SVG answer paths matched 1.4.1, and all ten practice rows fit with zero math fallbacks.

## Compare a real withheld page

For a same-text word and gap breakdown, use the [writer diagnosis workflow](diagnose.md).

1. Choose a page from an entire assignment held out of fitting. Check the source hash against the fitted words. Inspect the page locally and manually transcribe the confirmed visible writing. Where there is a crossed-out line or an ambiguous mark, record the omission. Keep the scan, transcript, comparison images and profile private.
2. Render the original at the comparison DPI. Record the effective resolution of any embedded raster from its pixel dimensions and page size. Preserve the page size and aspect ratio. Create a separate PDF template with the same dimensions and only the confirmed printed prompts. Review any removed identity regions visually.
3. Use `worksheet` for whole English and math rows. For rows containing both, the installed kit includes `examples/replay_scan_rows.py`. Give each row a stable ID, a blank box in top-left PDF points and a list of text or MathText parts. The script reuses the fitted PenGPT renderer, matched math and the scan output stage.

~~~json
{
  "format": "inknote-scan-replay/1",
  "rows": [
    {"id": "demo-1", "box_pt": [60, 130, 525, 190],
     "parts": [{"text": "Differentiate"}, {"math": "y=x^2"}, {"text": "on this interval."}]}
  ]
}
~~~

~~~powershell
& '.\.venv\Scripts\python.exe' -I -B '.\examples\replay_scan_rows.py' --template 'comparison-template.pdf' --rows 'rows.json' --profile 'local-profile\profile.json' --cache 'local-model-cache' --seed 27 --ink-finish scan-contrast --out 'comparison-new'
~~~

4. Run the prior version and the candidate with identical content, profile, seed and row boxes. Keep the ink scale at the default 0.87 when isolating the finish. Adjust `--ink-scale` separately if the true letters are taller or smaller. Place the full pages side by side at the same scale, with labels outside the reference and a visible generated-practice label on the replay. Make detail panels by cropping at 1:1 resolution and padding the panels rather than scaling individual words.
5. Judge the full page for word spacing, writing height and baseline variation. Inspect the same words and formulas for near-black cores, stroke-width changes, joins, short strokes and small gaps. Record fallback math and verify that the print is intact. For a quantitative check, threshold each 300 DPI ink window at the same gray level, measure gray in its eroded core and use the distance to the boundary as a thickness proxy. Keep an additional row or page for a final check after selecting the finish.

The high-contrast mode uses black ink, a two-sample spread at 600 DPI and a clipped opacity gain of 1.16 after area sampling. The pre-sampling blur is 0.88 sample pixels. Use `run.json` for the exact parameters. Compare the scan and replay across multiple rows before choosing the darker preset or changing the ink scale.
