# Pipeline Intelligence Design (approved)

## Goal
Make OpenCoeus faster and more accurate by adding the full requested pipeline: ingestion/watch, multimodal extraction, stronger semantic indexing, hybrid decisioning (rules+AI, centroid+kNN, zero/few-shot LLM, clustering), context memory, and safer execution/HITL.

## Design
- **Ingestion/monitoring:** keep batch scan; add `WatchService` (polling fallback, optional watchdog) that detects create/modify/delete/move and queues scan/analyze. Reuses scanner exclusions/debounce.
- **Multimodal extraction:** existing PDF/Office/text/image OCR kept; add `AudioVideoExtractor` for audio/video metadata (mutagen/ffprobe when present, else filename/size); metadata becomes searchable text/profile.
- **Semantic/indexing:** keep chunk embeddings + caches; add document centroid vectors and `VectorIndex` (numpy cosine kNN) for fast routing/search support; centroid persisted per analysis.
- **Decision/classification (priority):**
  - Hybrid rules + semantic (existing) baseline.
  - Centroid/kNN routing from confirmed/analyzed vectors (fast evidence/override when margin strong).
  - Zero/few-shot LLM structured classification over allowed labels (local Ollama JSON) when uncertain; never trusted blindly.
  - Unsupervised clustering (k-means) for uncategorized/bulk grouping suggestions (no auto-move).
  - Final confidence = calibrated score+margin; conflict/low evidence => `Unclassified` + review.
- **Context memory:** `ContextMemory` repo/service stores confirmed category/folder/name decisions and per-folder exemplars; feeds classifier priors, folder recommender, and LLM context.
- **Execution/safety/HITL:** keep preview/approve/execute/no-overwrite/undo. Add confidence gate reasons, duplicate/collision checks, dry-run notes; watcher outputs go to review queue only.

## Tests
Add/extend pytest for classifier cascade (kNN/centroid/abstain), clustering, media extraction, watch queue, context memory influence, and safety gates. Run non-UI suite.
