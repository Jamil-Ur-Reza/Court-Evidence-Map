# SCOTUS Evidence Map

Auditable, evidence-grounded RAG over U.S. Supreme Court oral arguments. For each case it builds a
**position map**: the question presented, each advocate's main arguments, and each justice's concerns
and apparent lean. **Every claim must quote the transcript turn it rests on, or it is not shown.**

Portfolio project. Theme: "AI you can verify". Owner: Jamil.

## Working rules for Claude Code

- Do **one task at a time** from the Task list below, in order. Do not start the next task early.
- When you finish a task, run its **Check**, show the output, tick the box in this file, and **stop**
  for Jamil's review. Wait for an explicit "go" before starting the next task.
- If a check fails, fix it within the same task. If a source or URL behaves differently than this file
  says, stop and report what you saw. Do not invent a workaround dataset.
- Never fabricate data, quotes, votes or metric numbers. Raw downloads go in `data/raw/` and are not
  committed. Processed files go in `data/processed/`.
- Keep secrets in `.env` (never committed). Add `.env.example` with the variable names.
- LLM calls go through OpenRouter (`src/sem/llm.py`). Before changing that code, check the current
  OpenRouter docs and the model's provider page for structured-output and tool-call support. Do not
  rely on memory. Every request and response is cached by request hash for replay.
- Be polite to public servers: cache every HTTP response on disk, add a 1 second delay between
  requests, and send a descriptive User-Agent with no personal details.
- Jamil commits. After each finished task, stage the files and suggest a commit message; never run
  `git commit`. Ask before pushing, creating a remote repo, or deploying.

## Stack

- Python 3.12, `uv` for env and deps, `ruff` + `pytest`
- Postgres 16 + pgvector in Docker (`docker-compose.yml`)
- LangGraph for the pipeline graph, FastAPI for the service
- LLM: OpenRouter chat completions via `httpx`, model `google/gemma-4-26b-a4b-it` (free tier, BYOK
  with Google AI Studio). Set by `LLM_MODEL` in `.env`. The provider ignores `response_format`, so
  structured output uses a forced tool call, validated with pydantic and re-asked once if invalid.
  Extractor and verifier use **different prompts, and ideally different models** (today: same model;
  a second verifier model is an open improvement)
  Long-context eval calls (baselines, faithfulness judge) use paid providers of the same model
  (`LLM_LONG_MODEL`, `sem.llm.LONG_PROVIDER`): the free tier caps input at 16k tokens per minute.
- MCP server (Python MCP SDK) exposing the case maps
- Eval: own harness + DeepEval or Ragas for LLM-as-judge faithfulness
- Front end: Next.js on Vercel (task 12)

Suggested layout:

```
scotus-evidence-map/
  CLAUDE.md
  pyproject.toml
  docker-compose.yml
  .env.example
  src/sem/
    ingest/      # scotus_pdfs.py, oyez.py, scdb.py, align.py
    index/       # chunking, embeddings, hybrid retrieval
    pipeline/    # extract.py, quote_check.py, verify.py, synthesize.py, graph.py
    audit/       # append-only audit log
    eval/        # metrics, baselines, reports
    api/         # FastAPI app
    mcp/         # MCP server
  data/raw/  data/processed/  data/gold/
  tests/
  web/           # Next.js demo
```

## Pipeline

1. **Ingest** - Oyez turns + official PDFs + SCDB votes
2. **Turn chunks** - one chunk per speaker turn: speaker, role, side, turn id, timestamp, page:line
3. **Hybrid retrieval** - BM25 + pgvector, filtered by speaker/topic, reranked
4. **Claim extraction** - schema-constrained; each claim = `{speaker, stance, claim, quote, turn_id}`
5. **Quote check** (deterministic code) - the quote must exist in the cited turn, else -> Refused
6. **Verifier** (separate LLM judge) - does the quote support the claim? supported / partial /
   unsupported. Unsupported -> Refused (logged, never shown, never rewritten)
7. **Position map** - per justice: concerns + apparent lean (petitioner / respondent / unclear) +
   confidence, citing the verified claims used
8. **Serve** - FastAPI + MCP server + web demo

**Audit log** (append-only) for every claim: retrieval set, quote, quote-check result, verifier
verdict and score, model id, prompt hash, timestamp. Any run must be replayable from it.

## Dataset (links verified 2026-12-08)

| Source | What it gives | Role |
| --- | --- | --- |
| supremecourt.gov OT2024 transcripts: https://www.supremecourt.gov/oral_arguments/argument_transcript/2024 | 62 official PDFs with page + line numbers. Example: https://www.supremecourt.gov/oral_arguments/argument_transcripts/2024/23-477_hgdj.pdf (United States v. Skrmetti) | Citation anchor (page:line) |
| Oyez API case JSON: `https://api.oyez.org/cases/2024/<docket>` e.g. https://api.oyez.org/cases/2024/23-477 | Case facts, question, `oral_argument_audio[].href` | Metadata + link to the transcript |
| Oyez argument JSON, e.g. https://api.oyez.org/case_media/oral_argument_audio/25673 | `transcript.sections[].turns[]` with `speaker.name`, `start`, `stop`, `text_blocks[].text` | Speaker turns + timestamps |
| Supreme Court Database, 2026 Release 01: https://scdb.la.psu.edu/data/2026-release-01/ | Justice Centered CSV, one row per justice vote, terms 1946 to 2025 | Vote labels (ground truth) |
| ConvoKit Supreme Court corpus: https://convokit.cornell.edu/documentation/supreme.html | Utterances split by speaker, `votes_side` per justice. **`supreme-2023` is not on the download server (404, checked 2026-12-10); newest is `supreme-2019`.** | Not used (see Splits) |
| CourtListener oral arguments: https://www.courtlistener.com/audio/ | Audio-synced transcripts (no bulk download documented) | Optional demo timestamp links |

Known facts and gotchas:
- Oyez `decisions` is **null for OT2024** (no per-justice votes). Take all votes from SCDB, joined on docket.
- SCDB download buttons are generated links on the release page. Download by hand from that page
  (Justice Centered, Docket, CSV) into `data/raw/scdb/`. Cite SCDB as its page asks.
- Oyez turns have timestamps but no page:line, so task 5 aligns them to the PDF text.
- Oyez `cases/2024/24-109` (Louisiana v. Callais, reargued) returns a list of unrelated cases, not a
  case object, so it has no turns. It is left out of the test set.

Splits:
- **Dev**: 8 OT2023 cases (seed 7), built with the same ingest as the test set (Oyez + PDFs + SCDB),
  for prompt and threshold tuning. Decisions in `reports/dev/decisions.md`. OT2023 `141-Orig` has
  no Oyez case and no SCDB row.
- **Test**: 50 OT2024 cases, frozen, used only for reported numbers
- **Gold**: 10 test cases with hand-labelled claims and supporting turns (citation recall)
- **Trick questions**: about 150 questions the transcript cannot answer (refusal tests)

## Method

1. Structure-aware chunking: one chunk per speaker turn. Never split across speakers.
2. Hybrid retrieval per speaker (BM25 + embeddings in pgvector), reranked. Extraction sees only retrieved turns.
3. Schema-constrained claim extraction with structured outputs. Quotes must be verbatim.
4. Deterministic quote check (exact, then normalised fuzzy match) against the cited turn.
5. Entailment verifier: separate judge prompt (ideally another model) sees only claim + quote.
6. Position synthesis per justice from verified claims only.
7. Audit record for every claim, kept or refused.
8. Baselines: (a) plain "summarize the transcript" prompt, (b) standard RAG with chunk-level citations.

Out of scope: legal advice, predicting future cases, summarizing written opinions or briefs.

## Metrics

| Metric | How | Target |
| --- | --- | --- |
| Quote validity | Quote found in cited turn | 100% after the check |
| Supported-claim precision (headline) | Verifier label; 100 claims hand-judged to calibrate | 95% or more |
| Citation recall | Gold claims matched by a published claim | 70% or more |
| Speaker attribution accuracy | Cited turn speaker == claim speaker | 98% or more |
| Faithfulness | LLM-as-judge (DeepEval or Ragas) over the full map | Report vs baselines |
| Refusal accuracy | Precision and recall on trick questions | 90% or more both |
| Lean vs vote agreement | Inferred lean vs SCDB vote, excluding "unclear"; report coverage | Report vs majority-class baseline |
| Judge agreement | Cohen's kappa, LLM judge vs hand labels | 0.7 or more |
| Cost and latency | Dollars and seconds per case | Report |

Targets are first guesses; set them properly after dev runs. Questions at argument are a weak signal
of a vote, so a modest lean-vs-vote score is honest, not a failure.

## Task list (one at a time, stop after each check)

- [x] **1. Set up the repo** - uv project, ruff, pytest, docker-compose with Postgres 16 + pgvector,
  `.env.example` (`ANTHROPIC_API_KEY`, `DATABASE_URL`), `.gitignore` (data/raw, .env), git init.
  **Check:** `docker compose up -d` then `uv run pytest` passes a smoke test that connects to Postgres
  and runs `CREATE EXTENSION IF NOT EXISTS vector`.
- [x] **2. Download the votes** - Jamil downloads Justice Centered, Docket, CSV from
  https://scdb.la.psu.edu/data/2026-release-01/ into `data/raw/scdb/`. Write `ingest/scdb.py` to load
  it. **Check:** rows exist for term 2024; print the row count and the 9 votes for docket 23-477.
- [x] **3. List the test cases** - scrape the PDF links from
  https://www.supremecourt.gov/oral_arguments/argument_transcript/2024 and download the PDFs to
  `data/raw/pdfs/2024/`. **Check:** 62 links found; the Skrmetti PDF (23-477_hgdj.pdf) downloads and
  its text extracts with page and line numbers.
- [x] **4. Pull speaker turns** - for each docket fetch `https://api.oyez.org/cases/2024/<docket>`,
  follow `oral_argument_audio[].href`, save turns (speaker, role, start, stop, text) to
  `data/processed/turns/<docket>.jsonl`. **Check:** the 23-477 argument
  (https://api.oyez.org/case_media/oral_argument_audio/25673) starts with John G. Roberts, Jr., then
  Elizabeth B. Prelogar; report how many of the 62 dockets have turns.
- [x] **5. Align turns to page:line** - fuzzy-match each Oyez turn to the PDF text so each turn carries a
  timestamp and a page:line range. **Check:** 95% or more of turns align; print 5 random aligned turns.
- [x] **6. Join votes** - match dockets to SCDB rows. **Check:** every case has 9 votes or a noted recusal;
  list any mismatches.
- [x] **7. Spike on 3 cases** - chunk + index, retrieval, extraction, quote check, verifier, audit log,
  position map for 3 cases (include 23-477). **Check:** write the 3 maps to `reports/spike/` as
  Markdown with clickable quotes; Jamil reads them. Go / no-go gate.
- [x] **8. Dev set** - OT2023 via our own ingest (ConvoKit `supreme-2023` does not exist), tune
  prompts and thresholds there.
  **Check:** dev metrics table printed; prompt versions recorded.
- [x] **9. Full run** - all test cases. **Check:** audit log has a row for every claim, kept and refused;
  print counts per case.
- [x] **10. Gold set and trick questions** - label 10 cases in `data/gold/`, write about 150 unanswerable
  questions. **Check:** schema validation passes; counts printed.
- [x] **11. Eval harness** - all metrics above plus both baselines. **Check:** `reports/eval.md` with the
  results table and charts, reproducible from one command.
- [ ] **12. Serve** - FastAPI endpoints, MCP server (`get_case_map`, `get_speaker_positions`,
  `ask_with_citations`), Next.js demo. **Check:** MCP server works from Claude Code / Claude Desktop;
  demo runs locally. Ask before deploying to Vercel.
- [ ] **13. Ship** - README with results, 60-second demo video, LinkedIn post draft.
  **Check:** Jamil reviews; ask before making the repo public.
