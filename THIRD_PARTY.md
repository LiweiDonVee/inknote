# Third-party software and models

Inknote's source is licensed under AGPL-3.0-only. The bundled Kalam font is licensed under SIL OFL 1.1. Its copyright notice and full terms are included with the font. [Kalam license](inknote/data/Kalam-OFL.txt)

The Windows lock files record runtime dependencies. PyMuPDF and MuPDF are offered by Artifex under the AGPL and under a commercial license. This project uses the open-source distribution. When packaging an environment with its dependencies, retain each dependency's notices and source obligations. [PyMuPDF licensing](https://pymupdf.io/licensing)

The model registry records exact revisions, source URLs, sizes and SHA-256 digests. The installer downloads selected assets separately from their upstream hosts.

| Asset | Upstream terms |
| --- | --- |
| PenGPT code | Apache-2.0 at the pinned commit. Its separate model release supplies the weights. [Code license](https://github.com/greydanus/pengpt/blob/3637f5c29989cd511bc3af90e3af1d2cbcdcb3e5/LICENSE) · [Weight release](https://github.com/greydanus/pengpt/releases/tag/models-2026-11-16) |
| InkSight | Apache-2.0 upstream repository. PenGPT's pinned release supplies the checkpoints and tokenizer used by the adapter. [InkSight license](https://github.com/google-research/inksight/blob/main/LICENSE) |
| PenGPT public check photo | PenGPT attributes it to NIST Special Database 19 and labels the image public domain. The tool fetches this exact photo to run the public proof. [Attribution](https://github.com/greydanus/pengpt/blob/3637f5c29989cd511bc3af90e3af1d2cbcdcb3e5/README.md) |
| Eruku and Emuru VAE | Their pinned Hugging Face model cards list Apache-2.0 and MIT respectively. Review their terms if redistributing those assets. [Eruku](https://huggingface.co/blowing-up-groundhogs/eruku/tree/13f4f7501f0f1d7270da08fded134c57d3635705) · [Emuru VAE](https://huggingface.co/blowing-up-groundhogs/emuru_vae/tree/139f13a8ba9de13c318266c34bcaf71f9b877df4) |
| Other optional assets | The model registry identifies the upstream cards, revisions and declared licenses for T5, ByT5, TrOCR, the text-type classifier and the visual print checker. [Model registry](inknote/models.lock.json) |

Original benchmark phrases and the programmatically drawn geometry fixture are part of the project source. The repository is distributed as source files and the indicated font.
