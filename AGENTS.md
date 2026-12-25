# rese-archie

Workspace for writing scientific papers. The user is the author; agents propose, draft and check.

## How to work
- For any paper work, use the `research-paper` skill. It holds the stages, gates and evidence rules.
- Each paper lives in `papers/<short-name>/`. Create it with
  `python3 .claude/skills/research-paper/scripts/rp.py init papers/<short-name> --title "..."`.
- If the user names no paper, list `papers/` and ask which one. Work on one paper per session.
- Reply in the user's language.

## Agents
- One main agent, one stage per session. `state.json` carries progress between sessions.
- Stage 5 review runs in a new session (ideally a different model family if available), or in one subagent if the user agrees.
- Parallel agents only for separate reading tasks, such as several full texts, and only if the user agrees.

## Literature
- `rp.py lit search` works out of the box with its built-in 5-source engine (arXiv, OpenAlex, Crossref, PubMed, Semantic Scholar) — no external server required.
- If `../arxivLM` is running at `http://127.0.0.1:8000`, `rp.py lit search` (`--backend auto`) uses it automatically for semantic search and local DB caching. Do not edit `../arxivLM` from here.
- Existing Zotero/EndNote/Scopus libraries can be imported directly via `rp.py lit import <file.bib|.ris>`.

## Files and git
- Never edit `data/raw/`. Data, full texts and `literature.jsonl` stay out of git.
- Commit or push only when the user asks. Never send unpublished drafts or data to an outside service without asking.
- Edit the skill only in `.claude/skills/research-paper/`, then run
  `.claude/skills/research-paper/install.sh workspace .` to update the Antigravity copy in `.agents/`, and run `python3 -m unittest discover -s tests -v`.
