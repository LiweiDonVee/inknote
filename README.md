# Inknote

[简体中文](README.zh-CN.md)

Inknote measures and fits authorized non-signature handwriting locally. It exports labeled A4 notes and worksheet practice pages. PenGPT uses approved word crops with exact transcriptions. Eruku is an optional image backend.

## Try it on Windows

Use x64 CPython 3.10 with the Windows Python launcher and `uv` on PATH. Open PowerShell in this source directory.

```powershell
& .\setup.ps1 -Mcp
& .\inknote.cmd --json doctor
& .\inknote.cmd --json public-check --backend pengpt --out 'runs/public-pen'
& .\inknote.cmd --json render --profile 'runs/public-pen/profile.json' --text-file '.\examples\notes-with-math.txt' --math-style matched --seed 27 --out 'runs/demo'
```

Open `runs/demo/preview.pdf` and the page PNGs. Setup downloads pinned public assets. Use `-RenderOnly` with an existing PenGPT profile or `-SkipModels -ModelCache <directory>` with an existing cache. [Third-party terms](THIRD_PARTY.md)

The [validation examples](VALIDATION.md) include a model-free geometry demo, a same-text spacing diagnosis, and the public OCR comparison.

## Fit your own writing

```powershell
& .\inknote.cmd --json audit --input 'private-scans' --out 'private-audit'
& .\inknote.cmd --json shortlist --dataset 'private-audit' --out 'word-review'
```

Use the context sheet to find complete handwritten words. In the corresponding CSV rows, fill in `transcription` and set `status` to `approved`. Read the crop itself and verify the printed text and annotations have been excluded. Keep the scans, review and profile local.

```powershell
& .\inknote.cmd --json fit --dataset 'private-audit' --review 'word-review/priority-review.csv' --public-proof 'runs/public-pen' --out 'local-profile'
& .\inknote.cmd --json render --profile 'local-profile/profile.json' --text-file 'notes.txt' --out 'runs/notes'
```

Write notes in UTF-8 and place each formula on a separate `$$...$$` line.

## Local agent interface

Register the stdio server with an existing local workspace. Look up tool inputs in the client's tool list or run `inknote.cmd <command> --help` for CLI flags.

```json
{
  "mcpServers": {
    "inknote": {
      "command": "C:\\Tools\\inknote\\.venv\\Scripts\\inknote-mcp.exe",
      "args": ["--workspace", "C:\\Inknote Work"]
    }
  }
}
```

## Verify an installation

```powershell
& .\.venv\Scripts\python.exe -I -B -m unittest discover -s tests
& .\.venv\Scripts\python.exe -I -B '.\examples\check_local_mcp.py' --out 'runs/mcp-check'
```

Add `--profile 'runs/public-pen/profile.json'` to compare same-seed page rendering between CLI and MCP.

## License

The source uses AGPL-3.0-only. The bundled font and downloaded models have their own terms. [License](LICENSE) · [Third-party terms](THIRD_PARTY.md)
