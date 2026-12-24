# rese-archie

A structured, human-in-the-loop workspace for writing scientific papers from scratch with AI agents (Claude Code or Antigravity).

**You are the author.** The agent proposes, drafts, and checks; you choose the research question, approve every gate, and own every claim. All workflow rules live in the `research-paper` skill, and all mechanical checks + 5-source literature search are handled by a zero-dependency Python CLI (`rp.py` + `lit_engine.py`).

---

## Core Principles

- **7 gated stages with SHA-256 lockfiles:** Progress is tracked in `state.json`. Approving a gate hashes key deliverables so later edits cannot silently drift from approved decisions.
- **Built-in 5-source literature search (no server required):** `rp.py lit search` queries arXiv, OpenAlex, Crossref, PubMed, and Semantic Scholar directly with Union-Find deduplication, authoritative metadata merging, and BM25+RRF ranking — or automatically upgrades to a running `arxivLM` server when available. Also imports `.bib` / `.ris` exports from Zotero/EndNote/Scopus.
- **Pre-registration & exact cell provenance for numbers:** Confirmatory keys are pre-registered in `method.md` (`## Planned keys`, or `none: <reason>` for non-quantitative studies) and locked at Gate 2. Analysis scripts write study numbers to `results/values.json` with exact CSV/TSV/JSON cell addresses (`"at"`); prose uses `{{key}}` instead of hand-typed numbers, and `rp.py` verifies every planned key is both computed and reported in `draft.md`.
- **Verified citations & L3 hygiene:** Citations use `[@key]` or `[@key, p. 6]` from `refs.json` (bare `@key` is flagged), verified online against `doi.org`, Crossref (including retraction notices), OpenAlex, and Semantic Scholar. Notes track `read: fulltext|abstract` and `loc:` anchors; `rp.py` warns when an abstract-only source is cited for specific metrics, methods, or limitations.
- **Fresh-eyes review, claim-strength audit & 7-mode failure check:** Stage 5 uses blind pre-committed fatal-flaw criteria, a Concession Threshold anti-sycophancy rule, and self-fact-checking. Stage 6 checks strong/causal wording across the whole draft and revision diffs (`rp.py diff`), inspects figures, and enforces `rp.py audit` — a structured `audit.md` table covering all 7 AI research failure modes (Lu et al., 2026) with real file/`{{key}}` evidence plus every item of the declared reporting checklist (`C1..Cn`).
- **Token hygiene:** One paper and one stage per session. Bulk search results (`literature.jsonl`) and raw data are never dumped into agent context.

---

## Prerequisites

- **Python 3.10+** — required for `rp.py` and `lit_engine.py` (standard library only, zero `pip` install needed).
- **AI coding agent** — Claude Code (reads `CLAUDE.md` / `.claude/skills/`) or Antigravity (reads `AGENTS.md` / `.agents/skills/`).
- **Optional: `arxivLM`** — if running at `http://127.0.0.1:8000` (override with `ARXIVLM_URL`), `rp.py lit search` (`--backend auto`) uses it automatically for semantic vector search and persistent Postgres caching. Not required for normal use.
- **Optional environment variables for higher direct-search rate limits:** `RP_MAILTO` (polite pool for OpenAlex/Crossref), `OPENALEX_API_KEY`, `S2_API_KEY`, `NCBI_API_KEY`.
- **Optional: Pandoc + LaTeX engine (Stage 7 only)** — required for exporting to `docx`, `tex`, or `pdf` (defaults to `xelatex`). Markdown export (`--to md`) needs no external tools.

---

## Repository Structure

```text
rese-archie/
├── AGENTS.md                        # Workspace rules for agents
├── CLAUDE.md                        # Points Claude Code to AGENTS.md
├── tests/
│   ├── test_rp.py                   # Offline unit & end-to-end lifecycle tests
│   └── test_seeded_errors.py        # 17 seeded-error checks & token-budget guardrails
├── .claude/skills/research-paper/   # Canonical skill source (edit here)
│   ├── SKILL.md                     # Core rules & stage table
│   ├── stages/                      # 1-discover.md ... 7-finalize.md
│   ├── checklists/                  # Opt-in reporting checklists (ML, STROBE, PRISMA, Qual)
│   ├── scripts/
│   │   ├── rp.py                    # State, verification, diff-audit & export CLI
│   │   └── lit_engine.py            # Stdlib 5-source search, dedup, BM25+RRF, BibTeX/RIS import
│   ├── install.sh                   # Syncs skill to .agents/ or global dirs
│   └── NOTICE.md                    # Attribution & license
├── .agents/skills/research-paper/   # Synced copy for Antigravity
└── papers/                          # One folder per paper project
    └── <short-name>/
        ├── state.json               # Gates, SHA-256 locks, and audit log
        ├── brief.md                 # Question, scope, checklist type, venue, language
        ├── core.md                  # Search/import log & core prior-work table
        ├── notes.md                 # Structured <120-word notes with read: & loc:
        ├── refs.json                # CSL-JSON bibliography
        ├── method.md                # Locked design, analysis plan & ## Planned keys
        ├── data_report.md           # Cleaning losses & data quality verdict
        ├── outline.md               # Section budgets & claim-to-evidence map
        ├── draft.md                 # Manuscript with {{key}} and [@key]
        ├── review.md                # Simulated peer review & Fixed-when criteria
        ├── audit.md                 # 7-mode AI research failure audit & accepted warnings
        ├── process.md               # 1-page retrospective from rp.py log
        ├── data/raw/                # Read-only raw data (gitignored)
        ├── data/clean/              # Script-cleaned data (gitignored)
        ├── analysis/                # Reproducible cleaning & analysis scripts
        ├── results/                 # values.json, summary.md, tables
        ├── figures/                 # Generated plots
        ├── sources/                 # Full-text PDFs / .txt copies (gitignored)
        └── build/                   # Rendered paper & revision snapshots
```

---

## Quick Start

### 1. Initialize a new paper

From the `rese-archie` root, create a paper folder under `papers/`:

```bash
python3 .claude/skills/research-paper/scripts/rp.py init papers/my-paper --title "Working Title"
```

For convenience, alias `rp`:

```bash
alias rp='python3 /path/to/rese-archie/.claude/skills/research-paper/scripts/rp.py -C papers/my-paper'
```

### 2. Search or import literature immediately (no server setup required)

```bash
# Built-in 5-source search (arXiv, OpenAlex, Crossref, PubMed, Semantic Scholar)
rp lit search "retrieval augmented generation clinical" --max 200 --year-from 2022

# Or import an existing Zotero / EndNote / Scopus library
rp lit import library.bib --add-refs
```

*(Optional)* If you also run `../arxivLM` locally (`docker compose -f infra/docker-compose.yml up -d db && uv run uvicorn arxivlm.api.main:app --host 127.0.0.1 --port 8000`), `rp lit search` detects it automatically when `--backend auto` (the default).

### 3. Start working with your agent

Open a session in `rese-archie` and name the paper folder (e.g. *"Let's work on `papers/my-paper`"*). The agent runs `rp status`, loads only the current stage guide, and walks you through it.

> **Tip:** Start a fresh session after each approved gate—especially before **Stage 5 (Review)** (ideally using a different model family if available) and **Stage 6 (Verify)**.

---

## End-to-End Workflow (7 Gated Stages)

At every gate, the agent presents a ≤ 15-line summary (decisions, weakest point, what locks) and stops. Only after your explicit approval does it run:

```bash
rp approve <gate> --note "<your approval note>"
```

To backtrack cleanly when a later stage reveals an earlier flaw:

```bash
rp reopen <gate> --why "<reason>"
```

### Stage 1 — Discover (`stages/1-discover.md`)
- **Goal:** Define a question worth answering, backed by evidence of a real gap.
- **Process:** Intake (topic, study type/checklist, data, venue, language) → `rp lit search` / `rp lit import` → `rp lit list` & `rp lit show` → brainstorm gaps → actively try to *kill* each idea → pick 8–20 core papers (`rp lit add`) and read full texts for the 3–5 closest ones (recording `read: fulltext` and `loc:` page/section anchors in `notes.md`).
- **Outputs:** `brief.md`, `core.md`, `notes.md`, `refs.json`.
- **Gate 1 locks:** `brief.md`.

### Stage 2 — Design & Data (`stages/2-design.md`)
- **Goal:** Lock a valid methodology, pre-registered confirmatory keys, and clean data *before* seeing outcomes.
- **Process:** Match design ceiling to question → load matching opt-in checklist from `checklists/` → write `method.md` including `## Planned keys` (or `none: <reason>`) → check ethics/consent/licenses → pilot → clean `data/raw/` into `data/clean/` via scripts in `analysis/` → write `data_report.md`.
- **Outputs:** `method.md`, `data_report.md`, `data/clean/`.
- **Gate 2 locks:** `method.md`, `data_report.md`, `data/clean/` (requires `## Planned keys` or `none: <reason>`).

### Stage 3 — Analyze (`stages/3-analyze.md`)
- **Goal:** Reproducible results generated from `data/clean/` by one entry-point script (e.g. `analysis/run.sh`).
- **Process:** Run planned analyses first (extra analyses go in `exploratory_*`) → report effect sizes, uncertainty, and null results → suspect surprisingly strong results (M1/M3/M4/M5) → have the script write `results/values.json` (including `"at"` cell coordinates for CSV/TSV/JSON files) → generate tables/figures and inspect images with `rp figures` → cross-check with `rp numbers` (verifying 100% of `## Planned keys` and exact cell provenance) + independent recomputation of key numbers.
- **Outputs:** `results/values.json`, `results/summary.md`, tables, `figures/`.
- **Gate 3 locks:** `results/` (requires `rp numbers` to pass with zero errors).

### Stage 4 — Outline & Draft (`stages/4-draft.md`)
- **Goal:** A complete manuscript where every claim is backed by `{{key}}` or `[@key]`.
- **Process:** Write `outline.md` with word budgets and claim-to-evidence maps → **Gate 4** locks `outline.md` before prose → draft `draft.md` section by section → run `rp check --online` and `rp figures` to fix broken keys, figures, or references before review.
- **Outputs:** `outline.md`, `draft.md`.
- **Gate 4 locks:** `outline.md`.

### Stage 5 — Review & Coach (`stages/5-review.md`)
- **Goal:** Catch rejection-level flaws with fresh eyes, then fix them systematically.
- **Process (new session):**
  1. **Phase 1 (blind):** Commit 3–5 fatal-flaw criteria from `brief.md` + `method.md` before reading `draft.md`.
  2. **Phase 2:** Run `rp build`, read `build/paper.md` across four lenses (Editor, Method, Field, Opponent), self-fact-check every Critical/Major finding against `draft.md`, and write `review.md` with `Fixed when` criteria.
  3. **Coach (anti-sycophancy):** Present options; apply the Concession Threshold (score rebuttals 1–5; concede only at ≥ 4 with concrete evidence).
  4. **Revise:** Run `rp snapshot` (`build/draft.rN.md`) → fix Critical, then Major, then Minor in one batch, preserving hedges and updating statuses.
- **Outputs:** `review.md`, `build/draft.r*.md`, revised `draft.md`.
- **Gate 5:** Approves revised draft (max 2 review rounds).

### Stage 6 — Verify & Freeze (`stages/6-verify.md`)
- **Goal:** Confirm every fix is real, rule out the 7 AI research failure modes, verify all evidence, then freeze content.
- **Process (new session):**
  1. Run `rp diff` — compare edits against `Fixed when` and review automatic claim-strength escalation, lost-hedge, and dropped-`{{key}}` warnings.
  2. Run `rp check --online` (citations/DOIs/retractions/OpenAlex/S2/locators/bare `@key`/abstract-overclaim, planned keys & exact cell provenance, draft strong-wording check, figures, 8-word overlap, open review items, `audit.md`, diff drift; pass `--all` to show uncapped warnings).
  3. Run `rp pairs` to audit every cited sentence against `notes.md` (`loc:`) and full texts; run `rp figures` and visually inspect every image.
  4. `rp audit`, then fill in `audit.md`: the 7 AI research failure modes (M1–M7, Lu et al. 2026), each with a file or `{{key}}` as evidence, and every item of the declared checklist.
- **Gate 6 locks:** `draft.md`, `refs.json`, `results/`, `figures/`, `audit.md` (re-runs `rp check --online --require-audit` and blocks on any `ERROR` or `SUSPECTED` mode).

### Stage 7 — Finalize & Look Back (`stages/7-finalize.md`)
- **Goal:** Submission-ready output files, accurate AI disclosure, and a 1-page process record.
- **Process:** Confirm `rp status` has zero drift → `rp export --to md|docx|tex|pdf` → visually inspect layout → draft venue-specific AI disclosure from `rp log` and `audit.md` → write `process.md`.
- **Outputs:** `build/paper.<ext>`, `process.md`.
- **Gate 7:** Final sign-off.

---

## CLI Reference (`rp.py`)

Run from inside a paper folder, or pass `-C papers/<short-name>` from anywhere:

### Project State & Gates
```bash
rp.py init <folder> --title "Title"          # Create paper folder & state.json
rp.py status                                 # Current stage, approved gates, drift warnings
rp.py approve <1-7> --note "User approval"   # Validate, lock SHA-256 hashes, record approval
rp.py reopen <1-7> --why "Reason"            # Reopen gate N and all subsequent gates
rp.py log                                    # Print chronological history of events
```

### Literature (Direct 5-Source, Optional arxivLM, & Import)
```bash
rp.py lit search "<query>" [--backend auto|direct|arxivlm] [--sources arxiv,openalex,crossref,pubmed,s2] [--max 300] [--year-from 2020] [--year-to 2026]
rp.py lit import <file.bib|.ris|.jsonl> [--add-refs]
rp.py lit pull <query_id> [--max 300]        # Fetch results of a previous arxivLM query
rp.py lit list [--top 40] [--sort rank|year|citations] [--query 2] [--grep "terms"] [--since 2020]
rp.py lit show <n1> [n2 ...] [--chars 1200]  # Display metadata, source & abstract
rp.py lit add <n1> [n2 ...]                  # Add selected papers into refs.json
```

### Verification, Figures & Revision Tracking
```bash
rp.py numbers                                # Verify planned keys & results/values.json cell provenance
rp.py audit                                  # Write the blank audit.md table (M1-M7 + checklist items)
rp.py figures                                # Check referenced figures, dimensions & print visual checklist
rp.py check [--online] [--all] [--require-audit]  # Run all mechanical checks (caps warnings at 10 unless --all)
rp.py pairs                                  # List every cited sentence with [fulltext|abstract] tags
rp.py snapshot                               # Save draft.md -> build/draft.rN.md before revising
rp.py diff [--audit-only]                    # Unified diff + automatic claim-strength & value drift audit
```

### Building & Exporting
```bash
rp.py build                                  # Render build/paper.md (resolves {{key}} & [@key])
rp.py export --to md|docx|tex|pdf \
  [--csl style.csl] \
  [--reference-doc template.docx] \
  [--engine xelatex]                         # Export frozen manuscript (requires Gate 6)
```

---

## Testing & Maintaining the Skill

Edit skill files **only** in `.claude/skills/research-paper/`, sync the Antigravity copy, and run the offline test suite:

```bash
# Sync inside this workspace (.claude/skills -> .agents/skills)
.claude/skills/research-paper/install.sh workspace .

# Run all unit & end-to-end tests (stdlib unittest, zero dependencies)
python3 -m unittest discover -s tests -v
```

To install globally for all projects:

```bash
.claude/skills/research-paper/install.sh claude
.claude/skills/research-paper/install.sh antigravity
```

---

## Git & Data Safety

- **Never edit `data/raw/`.** All transformations must be scripted in `analysis/` and written to `data/clean/`.
- **Local-only artifacts:** `.gitignore` excludes `papers/*/data/`, `papers/*/sources/`, `papers/*/literature.jsonl`, and `papers/*/build/*` (except `papers/*/build/draft.r*.md`). Back up raw data and full texts separately.
- Never send unpublished drafts or private data to external services without explicit author approval.

---

## Attribution & License

The `research-paper` skill is a condensed, rewritten adaptation of [Academic Research Skills](https://github.com/Imbad0202/academic-research-skills) v3.24.7 by Cheng-I Wu, licensed under [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/). See [.claude/skills/research-paper/NOTICE.md](.claude/skills/research-paper/NOTICE.md) for details.
