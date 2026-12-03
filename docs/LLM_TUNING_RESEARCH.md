# Making Ollama + qwen2.5:3b faster and more accurate for OpenCoeus

Research report, 2026-12-03. Scope: the local rename/folder/classify path
(`app/intelligence/llm.py`, `prompt/document_analysis.txt`). Primary sources only:
vendor docs, model cards, llama.cpp source docs, and papers. Everything not backed by a
published measurement is marked **weak** and separated from measured facts.

Evidence grades used below: **A** vendor doc / model card, **B** published benchmark or
paper, **C** engineering inference with no published measurement.

---

## 0. Baseline measured on this machine

The dev machine is CPU-only for this workload (Ryzen 7 5700U, 16 threads; Ollama reports
`100% CPU`). Ollama 0.40.19, `qwen2.5:3b-instruct` Q4, `nomic-embed-text` also installed.
I sent the real
`document_analysis.txt` prompt, filled with a 6,000-char document, 72 folder paths and 40
categories, exactly as `LocalLLMClient` does (`temperature 0.1`, `format "json"`,
`num_predict 400`).

| Run | Context | `prompt_eval_count` | `eval_count` | Wall | Result |
|---|---|---|---|---|---|
| App settings (`llm.py:168`) | default | **2,050** | 400 | 103.9 s | JSON, but wrong shape (`{"Housing/2016/06": {...}}`) → app rejects it |
| `num_ctx: 8192` | 8192 | **4,575** | 155 | 124.9 s | valid JSON with the expected fields |

Two things follow from this, and they matter more than any tuning flag:

1. **The default context silently truncates the prompt.** The prompt is ~4,575 tokens, but
   with the default 4k window only 2,050 tokens were evaluated. The model echoed folder
   names from the tail of the prompt and dropped the instruction block at the top. The
   app then retries at `num_predict 800`, fails again, and falls back to deterministic
   naming. On this installation that is the normal path for a full-size prompt.
   (Verified again with a 15k-token synthetic prompt at `num_ctx 4096`: 2,050 tokens
   evaluated. The exact truncation rule is undocumented; the observed budget is roughly
   half the window, so size for the whole prompt, not the model's advertised context.)
2. **The 60 s timeout (`llm.py:81`) cannot be met on CPU.** The successful run took
   124.9 s; the failing one 103.9 s. Prompt evaluation, not generation, dominates: ~40
   prompt tokens/s here. The static instruction block alone is 10,502 chars ≈ 2,600
   tokens, i.e. more than half of a realistic prompt. Compressing the prompt is therefore
   the largest speed lever available on this hardware.

Also relevant: the app uses the same Ollama runtime for embeddings (`nomic-embed-text`)
and the LLM, so two models are resident. Ollama defaults to 5-minute `keep_alive`, which
means a batch that pauses longer than that pays a reload for both models.

---

## 1. Ollama runtime knobs

| Knob | What to set | Expected impact | Effort | Risk | Evidence |
|---|---|---|---|---|---|
| `num_ctx` | 8192 (or 6144 after prompt compression) | Fixes truncation; measured valid-vs-invalid above. Costs prompt-eval time and KV memory | S | Larger window costs RAM and latency; on CPU it is pure cost | A: [context length](https://docs.ollama.com/context-length) |
| `keep_alive` | `-1` per request, or `OLLAMA_KEEP_ALIVE=-1` | Removes cold-load per batch. Default is 5 min | S | Both models stay resident (~2.2 GB + 0.3 GB) | A: [FAQ](https://docs.ollama.com/faq) |
| preload | empty `/api/generate` with the model at startup | First real document does not pay load time | S | None | A: FAQ (same page) |
| `num_predict` | 200–250 instead of 400/800 | Caps worst-case generation; the valid run used 155 tokens. At ~8 gen tokens/s, a 400-token ramble costs ~30 s extra | S | Too low truncates the JSON → parse failure. Measure the p99 output length first | A: [API options](https://docs.ollama.com/api/generate) |
| `temperature` | 0 | Deterministic output, fewer schema-valid-but-wrong repeats; no meaningful speed effect | S | Loses sample diversity (irrelevant for extraction) | A: [structured outputs](https://docs.ollama.com/capabilities/structured-outputs) |
| `OLLAMA_NUM_PARALLEL` | leave at 1 unless the app sends concurrent requests | No effect on serial analysis; >1 multiplies KV memory and effective context | S | Memory blow-up for zero gain in a serial pipeline | A: [FAQ](https://docs.ollama.com/faq) |
| `OLLAMA_MAX_LOADED_MODELS` | 2 (LLM + embedder), not the default 3 | Prevents eviction thrash if a third model appears | S | More RAM held | A: FAQ |
| `OLLAMA_FLASH_ATTENTION` | `1` | Auto-enabled where supported; explicit avoids surprise. Little effect on CPU | S | None known | A: FAQ |
| `OLLAMA_KV_CACHE_TYPE` | `q8_0` if you raise `num_ctx` and are short on RAM | Halves KV cache, docs report no noticeable quality impact; `q4_0` has a small-to-medium loss and Qwen2's high-GQA attention is called out as more sensitive | S | Quantized KV is a quality risk at `q4_0`; verify on your corpus | A: FAQ |

Ollama exposes `num_batch` (default 512) and `num_thread`, but they are not in the
documented Modelfile table, and unknown options are warned about and ignored. They are the
wrong place to spend effort compared with prompt size ([api/types.go](https://raw.githubusercontent.com/ollama/ollama/main/api/types.go),
[Modelfile docs](https://docs.ollama.com/modelfile)).

**Not worth doing:** tuning speculative decoding. `draft_num_predict` only applies when a
draft model is available, and embedding an MTP head is not possible for Qwen2.5-3B; the
gain on a 3B target with a 0.5B draft is small and it adds a second model to keep warm
([Modelfile](https://docs.ollama.com/modelfile)).

---

## 2. Structured output: schema, not `"json"`

The app currently sends `format: "json"` (`llm.py:172`). That only guarantees
syntactically valid JSON, not the expected shape — which is exactly the failure observed
in §0.

Use a JSON Schema object as `format`. Ollama compiles it to a GBNF grammar in llama.cpp
and reports "more reliability and consistency than JSON mode". Two constraints from the
llama.cpp grammar implementation:

- Only a subset of JSON Schema is supported: no `uniqueItems`, `not`, `if/then/else`,
  remote `$ref`; nested `$ref` is unreliable.
- `additionalProperties: false` is the default and "produces faster grammars + reduces
  hallucinations". Avoid repeated optional fields (`x? x? x?`); use `x{0,N}`.
- The schema is not injected into the prompt, so keep a short field description in the
  prompt for semantics.

Cost, from JSONSchemaBench (Llama-3.1-8B, llama.cpp backend, A100, batch 1):

| Metric | Unconstrained | llama.cpp grammar |
|---|---|---|
| Time per output token | 15–16 ms | 27–30 ms |
| Grammar compile | — | 0.05–0.06 s |
| Schema coverage, simple / medium-hard | — | 0.95 / 0.39–0.57 |

So expect roughly 2× slower *per generated token*, not 2× wall time (constrained answers
are usually shorter), plus a small compile cost per unique schema. Quality can improve:
constrained decoding raised GSM8K accuracy by up to ~4 points in the same study.
Coverage is the real risk: complex schemas can silently fall back, so keep the schema
flat, with `enum` only where the value set is genuinely closed.

Counter-evidence worth knowing: "Let Me Speak Freely?" finds that stricter output-format
constraints reduce reasoning accuracy, and the effect grows with constraint complexity.
The prompt asks for judgement (category, folder, confidence), so constrain the *shape*,
not the reasoning path. Do not add a nested `analysis` object or force step-by-step fields.

Sources: [structured outputs](https://docs.ollama.com/capabilities/structured-outputs),
[blog](https://ollama.com/blog/structured-outputs),
[GBNF README](https://raw.githubusercontent.com/ggml-org/llama.cpp/master/grammars/README.md),
[JSONSchemaBench (arXiv 2501.10868)](https://arxiv.org/abs/2501.10868),
[Let Me Speak Freely? (arXiv 2408.02442)](https://arxiv.org/abs/2408.02442).

---

## 3. Prompt design

The current prompt is well-written for safety, but it is optimised for a 32k model, not a
4k one. Concretely:

| Change | Expected impact | Effort | Risk | Evidence |
|---|---|---|---|---|
| Compress the static block from ~2,600 to <600 tokens | ~2,000 tokens saved ≈ 50 s per document at the measured ~40 prompt tok/s; also removes truncation pressure | M | Rewriting must preserve the injection defences and category rules | C (measured token counts, inferred speed) |
| Move a compact output contract *after* the document text | Survives tail truncation; the observed failure lost the top-of-prompt schema | S | Duplication with §7; keep one authoritative copy | C (measured failure mode) |
| Trim document text from 6,000 to ~3,000 chars | ~750 tokens ≈ 19 s; for most documents the first 3k chars carry the title, date, parties | S | Long reports may hide the decisive section; keep the existing `uncertainties` behaviour | C |
| Replace 80 folder paths / 6,000 chars with top-10 retrieved candidates | ~1,300 tokens ≈ 33 s, less noise in the decision | M | Retrieval can miss the right folder; fall back to the full list when confidence is low | C |
| 2–3 short few-shot examples | Improves format/field consistency on small models | S | ~150–300 tokens; with 4k windows it competes with the document | C; ICL vs fine-tuning evidence is mixed ([Mosbach et al.](https://arxiv.org/abs/2305.16938)) |
| Keep `format` schema + "return JSON" instruction | Redundant but grounding; docs recommend both | S | None | A (structured outputs docs) |

Prompt-ordering detail: Ollama reuses the prompt prefix cache (`prompt_eval_cached_count`
in the API response). Keep stable content first (role, rules, categories) and volatile
content last (filename, folders, document). The current order already does this; do not
"tidy" it by moving the folder list above the categories, or every document pays full
prompt evaluation. Source: [API generate response fields](https://docs.ollama.com/api/generate).

Mosbach et al. is the relevant caution: few-shot in-context learning and few-shot
fine-tuning generalise similarly, but results swing with model size and example count
across 125M–30B models. Adding examples to a 3B is not a substitute for a better base
model.

---

## 4. Model choice: the biggest accuracy lever

`qwen2.5:3b-instruct` is the weakest link in the current stack. Its own model card reports
IFEval strict-prompt 58.2, versus 83.4 for `Qwen3-4B-Instruct-2507` — a 25-point gap on
exactly the skill this prompt exercises (follow a long list of formatting and field
rules). The Qwen3 model is Apache-2.0, 4.0B parameters, and available in Ollama as
`qwen3:4b-instruct-2507-q4_K_M` at 2.5 GB. (Qwen2.5-3B is Qwen Research License, not
Apache.)

| Option | Expected impact | Effort | Risk | Evidence |
|---|---|---|---|---|
| Swap to `qwen3:4b-instruct-2507-q4_K_M` | Large accuracy gain on instruction-following; likely 1.3–1.6× slower on CPU (inference, not measured here) | S | +0.6 GB RAM, slower; must re-run the prompt A/B | A for scores: [model card](https://huggingface.co/Qwen/Qwen3-4B-Instruct-2507), [Ollama tags](https://ollama.com/library/qwen3/tags); speed is C |
| Keep 3B, add embedding k-NN over already-filed docs | Suggests folder/name from nearest labelled neighbours; no generation, one embedding pass | M | Needs a labelled history; wrong neighbours mislead | B for embeddings: [Qwen3-Embedding-0.6B](https://huggingface.co/Qwen/Qwen3-Embedding-0.6B) |
| SetFit classifier for category/folder | Comparable to PEFT/PET with orders of magnitude fewer parameters and ~10× faster training; runs on CPU in ms | M | Needs ~8–16 labels per class; a new training artefact to ship | B: [SetFit (arXiv 2209.11055)](https://arxiv.org/abs/2209.11055) |

Embedding route details: `Qwen3-Embedding-0.6B` scores 64.33 mean on MTEB Multilingual,
70.70 on English v2, 66.83 classification (85.76 with the instruct variant), supports
32k context and MRL dimensions 32–1024, so a 256-dim index is cheap. `nomic-embed-text`
is already installed and adequate for a first k-NN experiment; upgrade only if retrieval
quality is the bottleneck.

System One (`/v1/systemone`) is tempting for cheap confidence-gated routing: one output
token, per-label probabilities, `confidence` field. But the docs do not make clear that
its models (Nimble, Tev1, Clef) run locally, and they are also offered through Ollama's
cloud. For a local-first app, verify local availability before designing around them; the
docs themselves warn that a higher confidence "does not guarantee the answer is correct".
Treat as **blocked** until that is confirmed. Sources: [decision capability](https://docs.ollama.com/capabilities/decision),
[API](https://docs.ollama.com/api/systemone).

---

## 5. Pipeline speed

| Change | Expected impact | Effort | Risk | Evidence |
|---|---|---|---|---|
| Keep the model warm (`keep_alive: -1`) + preload | Removes reload per idle gap; default eviction is 5 min | S | ~2.2 GB held | A: FAQ |
| Skip the LLM when the deterministic classifier is already confident | Saves the full 100 s+ call on easy documents; the repo's own H6 expects the LLM to change <10% of decisions | M | Confidence threshold must be tuned; silent quality drift | C + internal [RESEARCH_EVALUATION.md](RESEARCH_EVALUATION.md) H6 |
| Cache LLM results by content hash | Repeat scans cost nothing | S | Stale cache after prompt/model change; version the key | C |
| Raise the 60 s timeout only after shrinking the prompt | Prevents guaranteed failure on CPU | S | A slow model can stall a batch; keep a hard cap | C (measured 125 s) |
| One retry, same `num_predict`, with schema | Current 400→800 retry doubles cost on every failure | S | None | C |
| GPU / smaller quant | Largest wall-clock win on CPU-bound hardware | M | Hardware dependency; Q4_K_M already near the size floor | C |

What not to do: send several documents in one request. It looks like batching, but it
breaks the one-document/one-answer contract, makes per-document validation and retries
ambiguous, and no primary source supports it for this task.

llama.cpp server flags (`--cache-prompt`, `--cache-reuse`, `--cont-batching`,
`--slot-prompt-similarity`) are already enabled/defaulted in the server Ollama ships, and
Ollama does not expose them. The only actionable part is the prompt-prefix stability noted
in §3. Source: [llama.cpp server README](https://raw.githubusercontent.com/ggml-org/llama.cpp/master/tools/server/README.md).

Quantization context: Q4_K_M is 4.89 bpw; on llama.cpp's own Llama-3.1-8B bench, Q4_K_M
generated at 71.9 t/s versus 29.2 t/s for F16 (smaller quants are faster, with some
accuracy risk that an imatrix reduces). If the 4B model is too slow on CPU, Q4_K_M is
already the right trade; dropping to Q2/Q3 is not worth the accuracy loss for this task.
Source: [quantize README](https://raw.githubusercontent.com/ggml-org/llama.cpp/master/tools/quantize/README.md).

---

## 6. Accuracy techniques, ranked by leverage

1. **Fix truncation first.** No accuracy technique works while half the instructions are
   discarded. `num_ctx` ≥ prompt tokens + output headroom; verify with
   `prompt_eval_count` against a tokenizer estimate.
2. **Constrain the category with an `enum`.** Turns "invented category" from a model
   failure into an impossible output. Keep the post-validation as defence in depth.
   Effort S. Risk: a large enum makes the grammar bigger; with 40–200 paths this is fine.
3. **Model upgrade to Qwen3-4B-Instruct-2507.** Highest expected accuracy gain per hour of
   work, per the IFEval gap. Re-run the same 200-document A/B.
4. **Retrieval-grounded suggestions.** Show the model the 5–10 most similar already-filed
   documents (folder + final filename) as context, not 80 arbitrary folders. This is
   in-context learning with relevant examples, which is the setting where ICL works best.
   Effort M; evidence C/B.
5. **Confidence gating.** Keep the existing `review_required`/`confidence` contract; route
   low-confidence results to the deterministic fallback or human review instead of
   retrying the LLM. Retrying a 3B at a higher token cap mostly produces longer wrong
   answers.
6. **Deterministic post-processing.** The app already validates paths, extensions and
   category membership. Keep it; do not let schema validity replace semantic validation.

Weak or unproven for this task: self-consistency (3× cost for marginal gain at 3B),
chain-of-thought fields in the schema (contradicts the format-restriction evidence),
fine-tuning the 3B (SetFit/embedding route is cheaper), and "more few-shot examples"
beyond 3 (context cost, mixed evidence).

---

## 7. Published measurements, with caveats

| Study | Setting | Result | Caveat |
|---|---|---|---|
| JSONSchemaBench (2501.10868) | Llama-3.1-8B, llama.cpp, A100, batch 1 | 2× TPOT with grammar; up to +4 pts downstream accuracy; 0.39–0.57 schema coverage on medium/hard | Single model/backend; TPOT ≠ wall time |
| Let Me Speak Freely? (2408.02442) | Format-restricted prompting | Stricter formats reduce reasoning accuracy | Task-dependent; supports minimal schemas |
| Mosbach et al. (2305.16938) | 125M–30B, few-shot FT vs ICL | Similar generalisation; high variance with model size and #examples | Not this task; caution against "just add examples" |
| SetFit (2209.11055) | Few-shot text classification | Comparable to PEFT/PET, ~10× faster training, orders of magnitude fewer parameters | Classification, not generation |
| Qwen2.5-3B card / blog | IFEval strict | 58.2 | Vendor eval; prompt-sensitive |
| Qwen3-4B-Instruct-2507 card | IFEval strict | 83.4 | Vendor eval; different model family |
| Qwen3-Embedding-0.6B card | MTEB Multilingual | 64.33 mean; 66.83 classification | Embedding quality ≠ end-task accuracy |
| Ollama FAQ | KV cache types | q8_0 ≈ half memory, "no noticeable impact"; q4_0 small-medium loss; Qwen2 GQA more sensitive | Vendor claim, no benchmark table |
| llama.cpp quantize README | Llama-3.1-8B | Q4_K_M 4.89 bpw, 71.9 t/s vs F16 29.2 t/s | Throughput on their bench, not this CPU |

---

## 8. Recommended sequence

Do these in order; each is independently verifiable.

1. **Stop the bleeding (S, <1 h).** `num_ctx: 8192`, `num_predict: 250`,
   `temperature: 0`, `keep_alive: -1`, `format` = flat JSON schema with
   `additionalProperties: false`; preload at startup. Confirm `prompt_eval_count` is
   close to your own token count (no truncation) and that the response validates.
2. **Shrink the prompt (M, half a day).** Target <600 static tokens, move the output
   contract to the end, 3,000-char document, top-10 folders. On this CPU that is the
   difference between ~125 s and ~40 s per document, and it buys context headroom.
3. **Swap the model (S, 1 h + download).** `qwen3:4b-instruct-2507-q4_K_M`, same prompt,
   same A/B. Expect better field adherence; accept a slower per-document time and measure
   it rather than assuming.
4. **Add the non-LLM path (M–L).** Embedding k-NN over filed documents first; SetFit only
   if labels justify it. Use it to pre-select folders and to skip the LLM on easy cases.
5. **Only then** consider GPU, KV quantization, or System One.

## 9. Measurement plan

Log per request: `prompt_eval_count`, `prompt_eval_cached_count`, `eval_count`,
`load_duration`, `total_duration`, plus your own prompt token estimate. Truncation shows
up as `prompt_eval_count` well below the estimate; cache health shows up as a high
`prompt_eval_cached_count` on the second document.

A/B on the same 200 documents, stratified by type and text length:

- schema-valid rate (first attempt), fallback rate;
- category accuracy against a human label;
- filename accepted with zero edits / one edit (the repo's H3 definition);
- folder accepted as-is;
- p50/p95 wall time per document, split into prompt eval and generation;
- review-flag precision (flagged documents that really were wrong).

Change one variable per run. The prompt and model interact strongly, so a model swap
tested on the old prompt will understate or overstate the gain.

## 10. Sources

- https://docs.ollama.com/faq
- https://docs.ollama.com/context-length
- https://docs.ollama.com/api/generate
- https://docs.ollama.com/modelfile
- https://docs.ollama.com/capabilities/structured-outputs
- https://ollama.com/blog/structured-outputs
- https://docs.ollama.com/capabilities/decision
- https://docs.ollama.com/api/systemone
- https://docs.ollama.com/import
- https://raw.githubusercontent.com/ollama/ollama/main/api/types.go
- https://raw.githubusercontent.com/ggml-org/llama.cpp/master/grammars/README.md
- https://raw.githubusercontent.com/ggml-org/llama.cpp/master/tools/server/README.md
- https://raw.githubusercontent.com/ggml-org/llama.cpp/master/tools/quantize/README.md
- https://arxiv.org/abs/2501.10868
- https://arxiv.org/abs/2408.02442
- https://arxiv.org/abs/2305.16938
- https://arxiv.org/abs/2209.11055
- https://qwenlm.github.io/blog/qwen2.5-llm/
- https://huggingface.co/Qwen/Qwen3-4B-Instruct-2507
- https://huggingface.co/Qwen/Qwen3-Embedding-0.6B
- https://ollama.com/library/qwen3/tags

---

# Appendix — OpenCoeus code-path audit and measured baseline

Measured on the same CPU-only machine, 2026-12-03, against the working tree at
`4b097c4`. This appendix checks the recommendations above against the actual code and
adds the pipeline-level items the tuning research does not cover.

## A1. Truncation reproduced independently

A realistic prompt (6,000-char document, 72 folders, 40 categories) is 18,873 chars
≈ 4,700 tokens. Sending it with `num_predict: 1` isolates prompt evaluation:

| Context | `prompt_eval_count` | Wall | Meaning |
|---|---|---|---|
| default (4k) | **2,050** | 28.7 s | ~half the prompt dropped |
| `num_ctx: 8192` | **4,597** | 78.3 s | full prompt evaluated |

The default run is faster precisely because it discards more than half the input. That is
the wrong answer, fast. With the full prompt, one token already took 78 s, so the app's
60 s timeout (`app/intelligence/llm.py:81`) cannot succeed with the current prompt size.

A second, smaller case (short invoice, one existing folder, 2,304 prompt tokens) ran in
25.5 s: 3.4 s prompt evaluation + 18.3 s for 150 generated tokens (~8 tok/s). A minimal
prompt over the same document ran in 14.1 s. So on easy prompts **generation dominates**;
on full prompts **size and truncation dominate**. `num_predict` and prompt compression are
both real levers.

## A2. What a failed LLM call does to a batch

Five-document batch, LLM enabled, default settings:

- first file hit the 60 s timeout, so `_llm_failed_at` was set;
- the 30 s cooldown (`analysis_service.py:82`, `:1243-1249`) made every remaining file skip
  the LLM entirely;
- result: rules-only names such as `ThisAssignment`, `FinanceReport` for a board-minutes
  document, and `MONTHLY STATEMENT`; all routed to review.

So one slow call does not cost one file — it silently downgrades the rest of the batch.
The report's §5 "raise the timeout" item is necessary but not sufficient; the batch policy
needs to retry or surface the failure instead of quietly switching modes.

## A3. Speed findings in the code

| # | Finding | Where | Impact |
|---|---|---|---|
| S1 | Per-file LLM call is synchronous on the analysis thread; one stall blocks the batch | `analysis_service.py:309-340`, `llm.py:93-109` | dominant |
| S2 | Every file is re-hashed during analysis even though the scanner already hashed it | `analysis_service.py:466-470`; `scanning_service.py:188-193` | full extra corpus read |
| S3 | Execution re-hashes source and destination, and cross-device copies hash again | `executor.py:242-247,305-308`; `fsops.py:137-152` | 2–3 reads per move |
| S4 | Analysis cache stores extraction/chunks/classification only; cached files still pay the LLM | `analysis_service.py:472-481,549-550` | full LLM cost on re-runs |
| S5 | Embeddings are a blocking HTTP call per file on the same serial thread | `analysis_service.py:907-913`; `embeddings.py:176-194` | scales with files |
| S6 | Two DB transactions per file plus a global DB lock | `analysis_service.py:534-538,638-673`; `database.py:74,116,139` | caps future parallelism |
| S7 | Up to 80 folders / 6,000 chars are sent, unrelated to the candidate category | `llm.py:146-148` | tokens, noise |
| S8 | LLM is never gated by confidence; `llm_policy.should_use_llm` exists but is unused in production | `analysis_service.py:551-566`; `app/intelligence/llm_policy.py` | wasted calls |

## A4. Accuracy findings in the code

| # | Finding | Where | Impact |
|---|---|---|---|
| A1 | LLM category overrides the hybrid classifier unconditionally, even at lower confidence and with no margin requirement | `analysis_service.py:1116-1170` | plausible wrong label silently wins |
| A2 | A valid LLM filename beats deterministic content naming; observed model output for an invoice was `NW-2026-0042` (the invoice number) versus the rule name `NorthwindUtilitiesInvoice` | `analysis_service.py:598-633,1205-1230` | model can make names worse |
| A3 | Naming confidence is inherited from the template path and not recomputed when an LLM name wins | `naming_engine.py:170`; `analysis_service.py:1224-1229` | confidence misrepresents the source |
| A4 | Content naming is all-or-nothing: it needs both a confident entity and a document type, otherwise the file falls back to a flat template | `content_naming.py:183-184` | inconsistent naming |
| A5 | Only the first 80 folders are visible; the model can propose a near-duplicate of a folder it never saw | `llm.py:146-148`; `folder_recommender.py:38-60` | duplicate folders |
| A6 | No locale/language handling; casing, separators and date parsing are English-oriented | `entities.py`, `naming_engine.py` | weak on non-English corpora |
| A7 | Title precedence is conservative and good: a verified in-document title survives the model's suggestion | `analysis_service.py:1071-1077` | keep as is |

## A5. Recommended order, reconciled

1. **Fix truncation and the timeout together (S).** `num_ctx: 8192`, `num_predict: 250`,
   `temperature: 0`, `keep_alive: -1`, a flat JSON Schema, and a timeout above the measured
   worst case (180 s). Verify `prompt_eval_count` matches your prompt estimate and log
   `prompt_eval_cached_count`.
2. **Compress the prompt (M).** Target <600 static tokens, 3,000-char document, top-10
   retrieved folders, output contract at the end. This is what makes step 1 fast and keeps
   4k viable.
3. **Gate and cache the LLM (S–M).** Skip it when the hybrid classifier is already at or
   above `high_confidence`; cache validated output by content hash + model + prompt version.
   Surface a failed call instead of silently downgrading the rest of the batch.
4. **Separate extraction from naming (M).** Ask the model for title, organisation, date,
   category and summary; build the filename and folder from those validated fields with the
   deterministic engine, or require an LLM filename to beat the rule name. Do not let a
   3B model improvise filenames when the rules are already good.
5. **Make the category override conditional (S).** Require model confidence to meet or beat
   the hybrid confidence before replacing it; record disagreements as evidence.
6. **Remove redundant I/O (S–M).** Reuse the scan hash during analysis; trust it during
   move and verify by size + copy checksum; merge the two per-file transactions.
7. **Add the benchmark (S).** Log prompt/eval counts, schema-valid rate, fallback rate,
   accept-without-edit rate, folder acceptance and p50/p95 time. Without this, none of the
   above can be proven.

Bottom line: the reported accuracy problem is currently a **truncation problem first** and a
model-quality problem second. The reported speed problem is a **serial, uncached,
over-sized LLM request** problem. Steps 1–3 are cheap and should move both numbers more than
a model swap.

## A6. Measured result after steps 1–3

Applied: `num_ctx 8192`, `num_predict 250` (retry 500), `temperature 0`, `keep_alive -1`,
JSON-schema `format` with a category `enum`, 180 s timeout, a 381-word prompt, 3,000-char
document text, top-10 ranked folders, a confidence gate at `high_confidence`, and validated
model output cached with the extraction.

Same five documents, same CPU, fresh data directory:

| Measure | Before | After |
|---|---|---|
| First model document | 60.2 s timeout in the batch; 57–112 s manually | 27.1 s |
| Other low-confidence documents | skipped after the batch cooldown | 27.8 s / 23.4 s |
| High-confidence documents | still called the model | skipped (0.03 s each) |
| Five-file batch | 60.2 s with no usable model output | 78.5 s with three usable model results |
| Re-run, all five files | full model cost again | 0.09 s from cache |

Outcomes on this corpus: coursework was `ThisAssignment` before and
`coursework2 requirements design` after; board minutes went from `FinanceReport` /
`Business/Reports` to `board minutes 20260203` / `Documents/Trust Reports` with
`Government/Reports`; the invoice and statement now skip the model and keep their
deterministic names. The model is still a 3B model: one run labelled board minutes
`Unclassified` until the compact prompt regained the "dominant purpose" and "clear folder
match" rules. That is why steps 4–5 (build names from validated fields, conditional category
override) remain the next accuracy work.


