# rese-archie

A structured, human-in-the-loop workspace for writing scientific papers from scratch with AI agents (Claude Code or Antigravity).

**You are the author.** The agent proposes, drafts, and checks; you choose the research question, approve every gate, and own every claim. All workflow rules live in the `research-paper` skill, and all mechanical checks are handled by a zero-dependency Python CLI (`rp.py`).

---

## Core Principles

- **7 gated stages with lockfiles:** Progress is tracked in `state.json`. Approving a gate hashes key deliverables (SHA-256) so later edits cannot silently drift from approved decisions.
- **Single source of truth for numbers:** Analysis scripts write study numbers to `results/values.json` with their source files; prose references them as `{{key}}` instead of hand-typed numbers.
- **Verified citations:** Citations use `[@key]` from `refs.json`, verified online against `doi.org` and Crossref (existence, title match, standardized metadata, and retraction notices). Sources are explicitly tagged `fulltext` or `abstract` in `notes.md`.
- **Fresh-eyes review & verification:** Drafting, peer review, and verification run in separate sessions so the reviewer does not excuse its own writing. Revision criteria (`Fixed when`) are locked before editing, and diffs are audited against them.
- **Token hygiene:** One paper and one stage per session. Bulk search results (`literature.jsonl`) and raw data are never dumped into agent context.

---

## Prerequisites

- **Python 3.10+** — required for `rp.py` (standard library only, no `pip` install needed).
- **AI coding agent** — Claude Code (reads `CLAUDE.md` / `.claude/skills/`) or Antigravity (reads `AGENTS.md` / `.agents/skills/`).
- **arxivLM (optional, recommended for Stage 1)** — a separate literature-search service expected at `http://127.0.0.1:8000` (override with `ARXIVLM_URL`). Any other scholarly search tool is an acceptable fallback as long as you log it in `core.md`.
- **Pandoc + LaTeX engine (optional, Stage 7 only)** — required for exporting to `docx`, `tex`, or `pdf` (defaults to `xelatex`). Markdown export (`--to md`) requires no external tools.

---

## Repository Structure

```text
rese-archie/
├── AGENTS.md                        # Workspace rules for agents
├── CLAUDE.md                        # Points Claude Code to AGENTS.md
├── .claude/skills/research-paper/   # Canonical skill source (edit here)
│   ├── SKILL.md                     # Core rules & stage table
│   ├── stages/                      # 1-discover.md ... 7-finalize.md
│   ├── scripts/rp.py                # State, literature, check & export CLI
│   ├── install.sh                   # Syncs skill to .agents/ or global dirs
│   └── NOTICE.md                    # Attribution & license
├── .agents/skills/research-paper/   # Synced copy for Antigravity
└── papers/                          # One folder per paper project
    └── <short-name>/
        ├── state.json               # Gates, SHA-256 locks, and audit log
        ├── brief.md                 # Question, scope, venue, language
        ├── core.md                  # Search log & core prior-work table
        ├── notes.md                 # Structured <120-word notes per paper
        ├── refs.json                # CSL-JSON bibliography
        ├── method.md                # Locked design & analysis plan
        ├── data_report.md           # Cleaning losses & data quality verdict
        ├── outline.md               # Section budgets & claim-to-evidence map
        ├── draft.md                 # Manuscript with {{key}} and [@key]
        ├── review.md                # Simulated peer review & fix criteria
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

### 1. (Optional) Start `arxivLM`

If you use `arxivLM` for Stage 1 literature search, start it from its own repository (e.g. `../arxivLM`):

```bash
docker compose -f infra/docker-compose.yml up -d db
uv run uvicorn arxivlm.api.main:app --host 127.0.0.1 --port 8000
```

### 2. Initialize a new paper

From the `rese-archie` root, create a paper folder under `papers/`:

```bash
python3 .claude/skills/research-paper/scripts/rp.py init papers/my-paper --title "Working Title"
```

For convenience inside your shell, you can alias `rp.py` (or pass `-C papers/my-paper` from the repo root):

```bash
alias rp='python3 /path/to/rese-archie/.claude/skills/research-paper/scripts/rp.py -C papers/my-paper'
```

### 3. Start working with your agent

Open a new session in `rese-archie` and tell your agent which paper you are working on (for example: *"Let's work on `papers/my-paper`"*). The agent will run `rp.py status`, load only the current stage guide, and walk you through it.

> **Tip:** Start a fresh session after each approved gate—especially before **Stage 5 (Review)** and **Stage 6 (Verify)**. Everything needed to resume is persisted on disk.

---

## End-to-End Workflow (7 Gated Stages)

At every gate, the agent presents a short summary (≤ 15 lines) covering what was decided, the weakest point, and what approval locks in, then stops. Only after your explicit approval does it run:

```bash
rp approve <gate> --note "<your approval note>"
```

If a later stage reveals an earlier flaw, backtrack cleanly instead of patching around it:

```bash
rp reopen <gate> --why "<reason>"
```

### Stage 1 — Discover (`stages/1-discover.md`)
- **Goal:** Define a research question worth answering, backed by evidence of a real gap.
- **Process:** Intake (topic, data, deadline, target venue, paper language) → search literature via `rp lit search` → inspect titles/abstracts with `rp lit list` and `rp lit show` → brainstorm candidate gaps → actively try to *kill* each idea by searching for prior work → pick 8–20 core papers (`rp lit add`) and read full texts for the 3–5 closest ones.
- **Outputs:** `brief.md`, `core.md`, `notes.md`, `refs.json`.
- **Gate 1 locks:** `brief.md`.

### Stage 2 — Design & Data (`stages/2-design.md`)
- **Goal:** Lock a valid methodology and analysis plan *before* looking at outcomes, and verify data quality.
- **Process:** Align claim strength with design (causal vs. associational) → write full protocol in `method.md` → check ethics/consent/licenses → run a small pilot → clean `data/raw/` into `data/clean/` via scripts in `analysis/` (never edit `data/raw/` by hand) → produce `data_report.md`.
- **Outputs:** `method.md`, `data_report.md`, `data/clean/`.
- **Gate 2 locks:** `method.md`, `data_report.md`, `data/clean/`.

### Stage 3 — Analyze (`stages/3-analyze.md`)
- **Goal:** Reproducible results generated from `data/clean/` by a single entry-point script (e.g. `analysis/run.sh`).
- **Process:** Run planned analyses first (put extra analyses in `exploratory_*` files) → report effect sizes, uncertainty, and null results → sanity-check surprisingly strong results → have the script write `results/values.json` → generate tables and figures → cross-check with `rp numbers` and independent recomputation of the 3–5 key numbers.
- **Outputs:** `results/values.json`, `results/summary.md`, tables, `figures/`.
- **Gate 3 locks:** `results/` (requires `rp numbers` to pass with zero errors).

### Stage 4 — Outline & Draft (`stages/4-draft.md`)
- **Goal:** A complete manuscript where every claim is backed by `{{key}}` or `[@key]`.
- **Process:**
  1. Write `outline.md` with word budgets and claim-to-evidence mappings.
  2. **Gate 4** approves and locks `outline.md` *before* any prose is written.
  3. Draft `draft.md` section by section (Methods → Results → Discussion → Introduction → Conclusion → Abstract → Title), loading only that section's outline entry and cited notes.
  4. Run `rp check --online` to eliminate broken keys, missing values, or invalid DOIs before review.
- **Outputs:** `outline.md`, `draft.md`.
- **Gate 4 locks:** `outline.md`.

### Stage 5 — Review & Coach (`stages/5-review.md`)
- **Goal:** Catch rejection-level flaws with fresh eyes, then fix them systematically.
- **Process (new session):** Run `rp build` and read `build/paper.md` across four lenses (Editor, Method, Field, Opponent) → write `review.md` with a decision (`Accept` / `Minor` / `Major` / `Reject`) and pre-committed `Fixed when` criteria for every issue → coach through Critical/Major options with the author → run `rp snapshot` (`build/draft.rN.md`) → revise Critical, then Major, then Minor in one batch, updating statuses (`fixed`, `partly`, `rebutted`, `limitation`, `open`).
- **Outputs:** `review.md`, `build/draft.r*.md`, revised `draft.md`.
- **Gate 5:** Approves the revised draft (requires valid `review.md` and no `Reject` decision; max 2 review rounds).

### Stage 6 — Verify & Freeze (`stages/6-verify.md`)
- **Goal:** Confirm every fix is genuine, verify all evidence, and freeze manuscript content.
- **Process (new session):**
  1. Audit `rp diff` against each item's `Fixed when` criterion and check for unintended claim strengthening or dropped null results.
  2. Run `rp check --online` (verifies citations/DOIs/retractions, `values.json` provenance, hand-typed numbers, 8-word text overlap against abstracts/`sources/`, and open review items).
  3. Run `rp pairs` to check every cited sentence against `notes.md` (and full texts for core claims).
  4. Optionally run institutional similarity checks (Turnitin / iThenticate) on `build/paper.md`.
- **Gate 6 locks:** `draft.md`, `refs.json`, `results/`, `figures/` (automatically re-runs `rp check --online` and blocks if any `ERROR` remains). After Gate 6, only layout may change.

### Stage 7 — Finalize & Look Back (`stages/7-finalize.md`)
- **Goal:** Submission-ready output files and a brief process record.
- **Process:** Confirm `rp status` shows zero drift → export via `rp export --to md|docx|tex|pdf` → visually inspect tables, figures, equations, accents, and references → complete venue-specific submission statements (ethics, funding, COI, AI disclosure) → write a 1-page `process.md` from `rp log`.
- **Outputs:** `build/paper.<ext>`, `process.md`.
- **Gate 7:** Final sign-off.

### Entering Midway
If you already have an existing draft, initialize a paper folder and populate a short `brief.md`, `refs.json`, and `results/values.json` so Stages 5 and 6 can still run full mechanical checks against them.

---

## CLI Reference (`rp.py`)

Run from inside a paper folder, or pass `-C papers/<short-name>` from anywhere:

### Project State & Gates
```bash
rp.py init <folder> --title "Title"          # Create paper folder & state.json
rp.py status                                 # Current stage, approved gates, drift warnings
rp.py approve <1-7> --note "User approval"   # Validate, lock hashes, and record approval
rp.py reopen <1-7> --why "Reason"            # Reopen gate N and all subsequent gates
rp.py log                                    # Print chronological history of events
```

### Literature (arxivLM & Local Library)
```bash
rp.py lit search "<query>" [--max 300] [--year-from 2020] [--year-to 2026] [--timeout 900]
rp.py lit pull <query_id> [--max 300]        # Fetch results of a previously started query
rp.py lit list [--top 40] [--sort rank|year|citations] [--grep "terms"] [--since 2020]
rp.py lit show <n1> [n2 ...] [--chars 1200]  # Display metadata & abstract by row number
rp.py lit add <n1> [n2 ...]                  # Add selected papers into refs.json
```

### Verification & Revision Tracking
```bash
rp.py numbers                                # Verify results/values.json against source files
rp.py check [--online]                       # Run citations, numbers, overlap, and review checks
rp.py pairs                                  # List every sentence containing [@key] citations
rp.py snapshot                               # Save draft.md -> build/draft.rN.md before revising
rp.py diff                                   # Unified diff between latest snapshot and draft.md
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

## Maintaining & Syncing the Skill

Edit skill files **only** in `.claude/skills/research-paper/`, then sync the copy used by Antigravity:

```bash
# Sync inside this workspace (.claude/skills -> .agents/skills)
.claude/skills/research-paper/install.sh workspace .

# Or install globally for all projects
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
