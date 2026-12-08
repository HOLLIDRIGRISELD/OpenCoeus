# Project brief alignment

A short map between the software-project brief and this repository, for assessment and
portfolio use.

## The brief, in one line

Combine two emerging technologies to build a working, demonstrable prototype.

## Emerging technologies used

This project takes the "one technical + one non-technical" option.

| Pick | List entry | Where it lives in the app |
| --- | --- | --- |
| Technical | **AI (generative AI)** | A local `qwen2.5:3b-instruct` proposes categories, filenames and folders; `nomic-embed-text` embeddings drive semantic classification and search. All inference runs on `127.0.0.1`. |
| Non-technical | **Auditing algorithms** | Every proposal carries evidence and calibrated confidence, needs explicit human approval, is recorded in an append-only audit trail, and can be undone. |

**Thesis under test:** a generative model can automate document organisation without
becoming an unauditable black box. The generator proposes; the audit layer keeps it
accountable and reversible.

## Working prototype (not a mock-up)

- Runnable PySide6 desktop app (eight pages) and a CLI with feature parity.
- A deterministic demo-library generator (`opencoeus demo`) so a realistic messy folder can
  be produced without real private data — the brief allows simulating hard-to-get data.
- Real format detection, extraction (PDF/DOCX/PPTX/XLSX/text/images + optional OCR),
  chunking, classification, filename/folder recommendation, review, planning and
  no-overwrite execution.
- A pytest suite covering the database/FTS layer, locking, scanning, the analysis pipeline,
  organisation execution, search and runtime lifecycle.
- A local runtime (Ollama) with model auto-setup guidance on first launch.

## Technology credits

- **Open source.** PySide6/Qt, PyMuPDF, SQLAlchemy, python-docx, python-pptx, openpyxl,
  Pillow, NumPy, Tesseract OCR, Ollama, `qwen2.5` and `nomic-embed-text`. Licences and
  distribution obligations are listed in [`THIRD_PARTY_NOTICES.md`](../THIRD_PARTY_NOTICES.md).

## Scope and honest limitations

- Prototype scope, not a production product: single organisation root, English-centric
  category seed, optional OCR that needs a separately installed Tesseract binary.
- Classification and retrieval quality have not yet been measured on a labelled corpus; the
  evaluation plan is in [`RESEARCH_EVALUATION.md`](RESEARCH_EVALUATION.md).
- The deterministic hashing embedder keeps the system usable without a model, but it is
  lexical, not a trained semantic representation.
