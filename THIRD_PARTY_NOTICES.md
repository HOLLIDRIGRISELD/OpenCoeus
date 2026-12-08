# Third-party notices

OpenCoeus is distributed under the MIT licence (see `LICENSE`). It depends on the
following third-party components, each of which keeps its own licence. This file records
those components so a source distribution and any future binary build can honour their
terms.

## Runtime dependencies

| Component | Purpose | Licence |
| --- | --- | --- |
| PySide6 / Qt | Desktop UI framework | LGPL-3.0 (or commercial Qt licence) |
| SQLAlchemy | Database toolkit / ORM | MIT |
| PyMuPDF | PDF extraction | **AGPL-3.0** (or commercial Artifex licence) |
| python-docx | DOCX extraction | MIT |
| python-pptx | PPTX extraction | MIT |
| openpyxl | XLSX extraction | MIT |
| Pillow | Image handling | MIT-CMU (HPND) |
| NumPy | Numerical arrays | BSD-3-Clause |

## Optional and development dependencies

| Component | Purpose | Licence |
| --- | --- | --- |
| sentence-transformers | Optional in-process embedding backend (`ai` extra) | Apache-2.0 |
| PyTorch (via `ai` extra) | Backend for sentence-transformers | BSD-3-Clause |
| pytest | Test runner (`dev` extra) | MIT |
| ruff | Linting (`dev` extra) | MIT |

## External tools and models

| Component | Purpose | Licence |
| --- | --- | --- |
| Ollama | Local model runtime | MIT |
| qwen2.5:3b-instruct | Local generative LLM | Apache-2.0 |
| nomic-embed-text | Local embedding model | Apache-2.0 |
| Tesseract OCR | Optional image OCR | Apache-2.0 |

## Distribution obligations

- **PyMuPDF is AGPL-3.0.** Distributing a combined binary that links it carries AGPL
  obligations; the MIT licence on this repository's own code does not relicense PyMuPDF.
  For a public binary build, either comply with the AGPL (include corresponding source and
  notices) or obtain a commercial Artifex licence.
- **PySide6/Qt is LGPL-3.0.** A dynamically linked build must allow replacement of the Qt
  libraries and include the LGPL notice. Static linking changes these obligations.

Verify the exact licence text of each dependency at the version actually shipped before
publishing a binary. This document is informational, not legal advice.
