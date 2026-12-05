# Public validation

## 1.5.0rc3 matched formula check

Fixed-seed matched formulas preserve their positions while long fraction and radical strokes taper. The local 400 DPI check used the upstream public NIST profile and a synthetic two-page worksheet with fractions, radicals, a negative exponent, small scripts and integral bounds. The CLI and local MCP produced matching page pixels for both `render` and `worksheet`. The formulas used matched ink. The flattened worksheet drew one lossless image per page, with the original plot and visible generated-practice label.


## 1.5.0rc2 diagnostic check

The synthetic fixture uses the same word shapes on both sides and narrows the generated gaps by 52 pixels in total. At 300 DPI, the expected gap difference is about -4.4 mm with a word-width difference near zero. The report selects `review_word_spacing`.

~~~powershell
& '.\.venv\Scripts\python.exe' -I -B '.\examples\make_diagnosis_demo.py' --out 'runs/diagnosis-demo'
& '.\inknote.cmd' --json diagnose --run 'runs/diagnosis-demo/run' --profile 'runs/diagnosis-demo/profile.json' --reference 'runs/diagnosis-demo/reference.pdf' --review 'runs/diagnosis-demo/review.json' --out 'runs/diagnosis-result'
~~~

## Measure a synthetic page

This check uses the core environment without any model files. The example creates both the PDF and the reviewed region JSON.

~~~powershell
& '.\.venv\Scripts\python.exe' -I -B '.\examples\make_geometry_demo.py' --out 'runs/geometry-demo'
& '.\inknote.cmd' --json measure --pdf 'runs/geometry-demo/synthetic.pdf' --regions 'runs/geometry-demo/regions.json' --out 'runs/geometry-demo/measurements.json'
~~~

## 1.5.0rc1 Windows baseline


Inknote 1.5.0rc1 was tested on Windows 10 x64 with CPython 3.10.11 and a GeForce RTX 5080. Source installation used the Windows lock files and a verified local model cache. A separate empty-cache run fetched and verified the three light PenGPT assets.

- 34 unit tests passed. They cover read-only inputs, Unicode paths, PDF blanks and labels, formulas, reviewed geometry and local agent receipts.
- The local PenGPT worker fitted 9 usable words from the pinned upstream NIST sample. Its network denial probe passed. It produced a labeled SVG and generated a 300 DPI A4 PDF/PNG/SVG with an exponent, subscript, fraction and bounded integral.
- Eruku's separate CUDA environment read the same public reference. Its network denial probe passed. It exported the generated page as PNG and PDF.
- A separate MCP caller discovered the tools and measured 14 synthetic regions. The CLI and MCP measurement files were identical. Their same-seed public-profile page images were pixel-identical.

## Local OCR comparison

The run used seed 27, 20 English sentences and two paragraphs from `examples/benchmark.txt`. PenGPT and Eruku used the same fitted public reference. The baseline used the bundled Kalam font. All three exported 2480 × 3508 pixel pages at 300 DPI. Local TrOCR evaluated 1,219 characters per method.

| Method | Character errors | Substitutions | Deletions | Insertions | Median line | Whole run |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| PenGPT | 8.37% | 34 | 30 | 38 | 1.10 s | 34.61 s |
| Eruku | 5.09% | 16 | 8 | 38 | 6.78 s | 211.84 s |
| Kalam baseline | 4.51% | 3 | 1 | 51 | 0.003 s | 2.06 s |

The three runs completed with zero failed cases. OCR measures text readability. To assess resemblance, use the visual comparison route on an authorized held-out writing sample.

## Reproduce the public comparison

```powershell
& .\setup.ps1 -Mcp -Eruku -TrOCR
$ink = (Resolve-Path .\inknote.cmd).Path
& $ink --json public-check --backend pengpt --out 'runs/public-pen'
$profile = 'runs/public-pen/profile.json'
& $ink --json public-check --backend eruku --profile $profile --out 'runs/public-eruku'
foreach ($method in 'pengpt','eruku','font') {
    & $ink --json render --backend $method --profile $profile --font '.\inknote\data\Kalam-Regular.ttf' --text-file '.\examples\benchmark.txt' --seed 27 --keep-failures --out "runs/bench-$method"
}
& $ink --json evaluate --run 'runs/bench-pengpt' --run 'runs/bench-eruku' --run 'runs/bench-font' --ocr trocr --seed 27 --out 'runs/comparison'
```

Inspect `metrics.json`, `manual-review.csv` and the anonymous `blind.pdf`. Release validation covers the Windows path described here.
