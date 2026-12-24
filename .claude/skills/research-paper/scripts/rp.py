#!/usr/bin/env python3
"""Project state, literature access and mechanical checks for the research-paper skill (stdlib only)."""

from __future__ import annotations

import argparse
import csv
import difflib
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

# Allow importing sibling lit_engine.py whether rp.py is run directly or imported in tests.
_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

import lit_engine  # noqa: E402
from lit_engine import fold  # noqa: E402

STAGES = {1: "Discover", 2: "Design & data", 3: "Analyze", 4: "Draft", 5: "Review", 6: "Verify", 7: "Finalize"}
REQUIRED = {
    1: ["brief.md", "core.md", "notes.md", "refs.json"],
    2: ["method.md", "data_report.md"],
    3: ["results/values.json", "results/summary.md"],
    4: ["outline.md"],
    5: ["draft.md", "review.md"],
    6: ["draft.md", "refs.json", "review.md", "results/values.json", "audit.md"],
    7: ["process.md"],
}
LOCKS = {
    1: ["brief.md"],
    2: ["method.md", "data_report.md", "data/clean"],
    3: ["results"],
    4: ["outline.md"],
    5: [],
    6: ["draft.md", "refs.json", "results", "figures", "audit.md"],
    7: [],
}
API = os.environ.get("ARXIVLM_URL", "http://127.0.0.1:8000")
UA = "research-paper-skill/2.0"
KEY = r"[A-Za-z][\w:-]*"
VALUE_RE = re.compile(r"\{\{\s*(" + KEY + r")\s*\}\}")
_CITE = "@" + KEY + r"(?:,[^\[\];@]*)?"  # @key or @key, p. 6
CITE_RE = re.compile(r"\[(" + _CITE + r"(?:\s*;\s*" + _CITE + r")*)\]")
BARE_CITE_RE = re.compile(r"(?<![\w@/.])@" + KEY)
NUM_RE = re.compile(r"-?\d[\d,]*(?:\.\d+)?(?:[eE][-+]?\d+)?")
FIG_MD_RE = re.compile(r"!\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
FIG_TEX_RE = re.compile(r"\\includegraphics(?:\[[^\]]*\])?\{([^}]+)\}")
CLOSED = {"fixed", "rebutted", "limitation"}
AUDIT_NAMES = {
    "M1": "Implementation bug passing self-review",
    "M2": "Hallucinated or unfaithful citation",
    "M3": "Hallucinated experimental result",
    "M4": "Shortcut reliance or weak baseline",
    "M5": "Bug reframed as novel insight",
    "M6": "Methodology fabrication or config drift",
    "M7": "Early-stage frame-lock",
}
AUDIT_MODES = tuple(AUDIT_NAMES)
AUDIT_STATUSES = {"clear", "suspected", "n/a", "overridden"}

LOCATOR_RE = re.compile(
    r"(?:^loc:[ \t]*(?!\W*(?:todo|tbd|none|n/?a|missing|unknown|xxx)\b)(?=.*\w)\S|\bpp?\.\s*\d|\bsec(?:tion)?\.?\s*[\dA-Za-z]|\btable\s*\d|\bfig(?:ure)?\.?\s*\d"
    r"|\beq(?:uation)?\.?\s*\d|§\s*\d|\bch(?:apter)?\.?\s*\d|\btrang\s*\d|\bmục\s*\d|\bbảng\s*\d|\bhình\s*\d)",
    re.I | re.M,
)
ABSTRACT_OVERCLAIM_RE = re.compile(
    r"(?:\b\d+(?:\.\d+)?%|\bp\s*[<=>]\s*0?\.\d+|\bn\s*=\s*\d+|\b95%\s*CI\b|\beffect size\b"
    r"|\bmethod(?:ology)?\b|\bprotocol\b|\bsample size\b|\blimitation(?:s)?\b|\bablation\b"
    r"|\bphương pháp\b|\bcỡ mẫu\b|\bhạn chế\b)",
    re.I,
)
STRONG_CLAIM_RE = re.compile(
    r"\b(?:proves?|proved|proven|proving|conclusively|definitively|undeniably|unequivocally"
    r"|causes?|caused by|causal effect|demonstrates? causally|establishes? causality"
    r"|first study to|first to (?:show|demonstrate|prove)|novel breakthrough"
    r"|significantly outperforms?|chứng minh chắc chắn|nghiên cứu đầu tiên)\b",
    re.I,
)
HEDGE_RE = re.compile(
    r"\b(?:may|might|could|suggests?|suggested|appears?|associated with|correlates?|correlated"
    r"|preliminary|tentative|within our sample|cannot establish|does not establish|potential(?:ly)?"
    r"|có thể|gợi ý|tương quan|liên quan đến)\b",
    re.I,
)

Issue = tuple[str, str]  # (level, message)


_CAUSE_SINGULAR_MOD_RE = re.compile(
    r"\b(?:a|an|the|one|this|that|its|their|our|root|leading|main|primary|underlying"
    r"|common|single|major|known|potential|possible|direct|indirect|exact)\s+$",
    re.I,
)
_CAUSE_PLURAL_MOD_RE = re.compile(
    r"\b(?:the|these|those|their|our|root|leading|main|primary|underlying|common|major"
    r"|known|multiple|various|other|different|potential|possible|several|many|both)\s+$",
    re.I,
)


def _strong_claim_matches(text: str) -> list[re.Match[str]]:
    """Return STRONG_CLAIM_RE matches excluding common noun uses of 'cause(s)'."""
    hits: list[re.Match[str]] = []
    for m in STRONG_CLAIM_RE.finditer(text):
        word = m.group(0).lower()
        if word in ("cause", "causes"):
            prefix = text[: m.start()]
            suffix = text[m.end() :]
            mod_re = _CAUSE_SINGULAR_MOD_RE if word == "cause" else _CAUSE_PLURAL_MOD_RE
            if prefix.endswith("-") or mod_re.search(prefix) or re.match(r"\s+of\b", suffix, re.I):
                continue
        hits.append(m)
    return hits


def _hedge_terms(text: str) -> set[str]:
    """Return hedging terms in text, excluding calendar month 'May'."""
    out: set[str] = set()
    for m in HEDGE_RE.finditer(text):
        word = m.group(0)
        if word == "May":
            prefix = text[: m.start()]
            suffix = text[m.end() :]
            if re.match(r"\s+\d{1,4}\b", suffix) or re.search(
                r"(?:\b\d{1,2}\s+|\b(?:in|by|since|from|until|before|after|of|during)\s+)$", prefix, re.I
            ):
                continue
        out.add(word.lower())
    return out


def die(msg: str) -> None:
    sys.exit(f"ERROR: {msg}")


def read(path: str) -> str:
    p = Path(path)
    return p.read_text(encoding="utf-8") if p.is_file() else ""


def load(path: str, default: Any) -> Any:
    text = read(path)
    if not text.strip():
        return default
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        die(f"{path} is not valid JSON: {exc}")


def save(path: str, data: Any) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(path + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    tmp.replace(path)


# ---------------------------------------------------------------- state


def state() -> dict[str, Any]:
    st = load("state.json", None)
    if st is None:
        die("no state.json here. Run init, or pass -C <paper folder>.")
    return dict(st)


def log(st: dict[str, Any], event: str, note: str = "") -> None:
    st["log"].append({"at": time.strftime("%Y-%m-%d %H:%M"), "event": event, "note": note})


def digest(patterns: list[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for name in patterns:
        p = Path(name)
        files = [p] if p.is_file() else sorted(f for f in p.rglob("*") if f.is_file()) if p.is_dir() else []
        for f in files:
            h = hashlib.sha256()
            with f.open("rb") as fh:
                for chunk in iter(lambda: fh.read(1 << 20), b""):
                    h.update(chunk)
            out[f.as_posix()] = h.hexdigest()
    return out


def drift(st: dict[str, Any], skip: int = 0) -> list[str]:
    out = []
    for gate, info in sorted(st["gates"].items()):
        if int(gate) == skip:
            continue
        now = digest(LOCKS[int(gate)])
        for f in sorted(set(now) | set(info["locked"])):
            if now.get(f) != info["locked"].get(f):
                out.append(f"gate {gate}: {f}")
    return out


def top_gate(st: dict[str, Any]) -> int:
    return max((int(g) for g in st["gates"]), default=0)


def cmd_init(a: argparse.Namespace) -> None:
    root = Path(a.folder).resolve()
    if (root / "state.json").exists():
        die(f"{root} already holds a paper project")
    for d in ("data/raw", "data/clean", "analysis", "results", "figures", "sources", "build"):
        (root / d).mkdir(parents=True, exist_ok=True)
    os.chdir(root)
    st: dict[str, Any] = {"title": a.title, "gates": {}, "log": []}
    log(st, "init", a.title)
    save("state.json", st)
    if not Path("refs.json").exists():
        save("refs.json", [])
    print(f"Created {root}. Next: stage 1.")


def cmd_status(a: argparse.Namespace) -> None:
    st = state()
    top = top_gate(st)
    print(f"{st['title']}\nApproved gates: {', '.join(sorted(st['gates'])) or 'none'}")
    if top == 7:
        print("Finished.")
    elif top == 4 and not Path("review.md").exists():
        print("Current stage: 4 Draft (outline approved; write draft.md, then go to stage 5)")
    else:
        print(f"Current stage: {top + 1} {STAGES[top + 1]}")
    for d in drift(st):
        print(f"CHANGED since approval, {d}")


def cmd_approve(a: argparse.Namespace) -> None:
    st, n = state(), a.gate
    top = top_gate(st)
    if n > top + 1:
        die(f"gate {top + 1} comes first")
    missing = [f for f in REQUIRED[n] if not read(f).strip()]
    if missing:
        die("missing or empty: " + ", ".join(missing))
    changed = drift(st, skip=n)
    if changed:
        die("approved files changed; re-approve or reopen that gate first:\n  " + "\n  ".join(changed))
    issues: list[Issue] = []
    if n == 2:
        issues = check_plan()
    elif n == 3:
        issues = check_numbers(draft=False)
    elif n == 5:
        issues = [i for i in check_review(final=False) if i[0] == "ERROR"]
    elif n == 6:
        issues = run_checks(online=True, require_audit=True)
    if report(issues):
        die(f"gate {n} not approved: fix the errors above")
    st["gates"][str(n)] = {"locked": digest(LOCKS[n])}
    log(st, f"gate {n} {'re-approved' if n <= top else 'approved'}", a.note)
    save("state.json", st)
    print(f"Gate {n} approved.")


def cmd_reopen(a: argparse.Namespace) -> None:
    st = state()
    st["gates"] = {g: v for g, v in st["gates"].items() if int(g) < a.gate}
    log(st, f"reopened from gate {a.gate}", a.why)
    save("state.json", st)
    print(f"Gates {a.gate} and later are open again.")


def cmd_log(a: argparse.Namespace) -> None:
    for e in state()["log"]:
        print(f"{e['at']}  {e['event']}" + (f": {e['note']}" if e["note"] else ""))


# ---------------------------------------------------------------- literature


def http(url: str, data: Any = None, accept: str = "application/json", timeout: float = 30) -> Any:
    body = None if data is None else json.dumps(data).encode()
    headers = {"User-Agent": UA, "Accept": accept, "Content-Type": "application/json"}
    with urllib.request.urlopen(urllib.request.Request(url, body, headers), timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def arxivlm_reachable(timeout: float = 0.8) -> bool:
    try:
        req = urllib.request.Request(API + "/healthz", headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status == 200
    except (urllib.error.URLError, OSError, ValueError):
        return False


def arxivlm(path: str, data: Any = None, timeout: float = 60) -> Any:
    try:
        return http(API + path, data, timeout=timeout)
    except urllib.error.HTTPError as exc:
        die(f"arxivLM answered {exc.code} for {path}: {exc.read().decode('utf-8', 'replace')[:300]}")
    except (urllib.error.URLError, OSError) as exc:
        die(
            f"cannot reach arxivLM at {API} ({exc}). Either use '--backend direct' (built-in 5-source search) "
            "or start arxivLM:\n"
            "  docker compose -f infra/docker-compose.yml up -d db\n"
            "  uv run uvicorn arxivlm.api.main:app --host 127.0.0.1 --port 8000"
        )


def library() -> list[dict[str, Any]]:
    return [json.loads(line) for line in read("literature.jsonl").splitlines() if line.strip()]


def save_library(papers: list[dict[str, Any]]) -> None:
    text = "".join(json.dumps(p, ensure_ascii=False) + "\n" for p in papers)
    Path("literature.jsonl").write_text(text, encoding="utf-8")


def merge_into_library(new_papers: list[dict[str, Any]], ranked: bool = False) -> tuple[int, int]:
    """Merge new papers into literature.jsonl, returning (added, total). Ranked papers keep their rank per query."""
    existing = library()
    if ranked and new_papers:
        q = 1 + max((int(x) for p in existing for x in p.get("hits", {})), default=0)
        new_papers = [{**p, "hits": {str(q): i}} for i, p in enumerate(new_papers, 1)]
        print(f"This is query {q}; show only its papers with: lit list --query {q}")
    before = len(existing)
    merged = lit_engine.dedup_and_merge(existing + new_papers)
    save_library(merged)
    return max(0, len(merged) - before), len(merged)


def pull(query_id: str, limit: int) -> None:
    fetched: list[dict[str, Any]] = []
    page, total = 1, 0
    while (page - 1) * 200 < limit:
        res = arxivlm(f"/search/{query_id}/papers?page={page}&page_size=200")
        total = res["total"]
        for i, p in enumerate(res["items"]):
            if (page - 1) * 200 + i < limit:
                fetched.append(p)
        if page * 200 >= total:
            break
        page += 1
    added, lib_total = merge_into_library(fetched, ranked=True)
    print(f"{total} papers for this query, {added} new here, {lib_total} in literature.jsonl")


def lit_search(a: argparse.Namespace) -> None:
    st = state()
    backend = a.backend
    if backend == "auto":
        backend = "arxivlm" if arxivlm_reachable() else "direct"

    if backend == "arxivlm":
        payload = {"query": a.query, "max_papers": a.max, "year_from": a.year_from, "year_to": a.year_to}
        res = arxivlm("/search", payload, timeout=180)
        qid, deadline = res["query_id"], time.time() + a.timeout
        while res["state"] not in ("ready", "failed"):
            if time.time() > deadline:
                die(f"still running after {a.timeout}s. Later: rp.py lit pull {qid}")
            time.sleep(3)
            res = arxivlm(f"/search/{qid}")
        if res["state"] == "failed":
            die(f"search {qid} failed; sources: {res.get('failed_sources')}")
        if res.get("failed_sources"):
            print("WARN: no answer from " + ", ".join(res["failed_sources"]))
        pull(qid, a.max)
        log(st, "search", f"{a.query} | arxivlm | query_id {qid} | {res['paper_count']} papers | version {res['latest_version']}")
        save("state.json", st)
        return

    try:
        sources = lit_engine.parse_sources_arg(a.sources)
    except ValueError as exc:
        die(str(exc))

    papers, counts, failed = lit_engine.direct_search(
        a.query,
        max_papers=a.max,
        year_from=a.year_from,
        year_to=a.year_to,
        sources=sources,
    )
    if failed:
        for src, err in sorted(failed.items()):
            print(f"WARN: {src} failed: {err[:140]}")
    if empty := [s for s in sources if counts.get(s) == 0]:
        print(f"WARN: 0 hits from {', '.join(empty)}; use fewer words, in English")
    if not papers and failed and len(failed) == len(sources):
        die("all scholarly sources failed; check network connection")
    added, total = merge_into_library(papers, ranked=True)
    src_summary = ", ".join(f"{s}={counts[s]}" for s in sources if s in counts)
    print(f"direct search ({src_summary}): {len(papers)} merged, {added} new here, {total} in literature.jsonl")
    log(st, "search", f"{a.query} | direct ({src_summary}) | {len(papers)} papers")
    save("state.json", st)


def lit_pull(a: argparse.Namespace) -> None:
    pull(a.query_id, a.max)


def lit_import(a: argparse.Namespace) -> None:
    st = state()
    path = Path(a.file)
    if not path.is_file():
        die(f"no file {path}")
    try:
        imported = lit_engine.parse_import_file(path)
    except (ValueError, json.JSONDecodeError) as exc:
        die(str(exc))
    if not imported:
        die(f"no valid paper records found in {path}")
    added, total = merge_into_library(imported)
    print(f"Imported {len(imported)} records from {path.name}: {added} new, {total} total in literature.jsonl")
    log(st, "import", f"{path.name} | {len(imported)} parsed | {added} new")
    save("state.json", st)
    if a.add_refs:
        _add_papers_to_refs(imported)


def lit_list(a: argparse.Namespace) -> None:
    words = fold(a.grep or "").split()
    rows = []
    for i, p in enumerate(library(), 1):
        hay = fold(p["title"] + " " + (p.get("abstract") or ""))
        year = int((p.get("first_published") or "0")[:4])
        if a.query and str(a.query) not in p.get("hits", {}):
            continue
        if all(w in hay for w in words) and year >= (a.since or 0):
            rows.append((i, year, p))
    if a.sort == "rank":  # fuse the ranks of all queries, so a later query is not buried under the first
        def score(r: tuple[int, int, dict[str, Any]]) -> float:
            hits = r[2].get("hits") or {"0": r[0]}
            return sum(1 / (60 + n) for q, n in hits.items() if not a.query or q == str(a.query))

        rows.sort(key=lambda r: -score(r))
    else:
        rows.sort(key=lambda r: -(r[1] if a.sort == "year" else (r[2].get("citation_count") or 0)))
    for i, year, p in rows[: a.top]:
        print(f"{i}\t{year or '?'}\tc{p.get('citation_count') or 0}\t{p['title'][:130]}")
    print(f"({min(a.top, len(rows))} of {len(rows)} matches)")


def pick(numbers: list[int]) -> list[dict[str, Any]]:
    lib = library()
    for n in numbers:
        if not 1 <= n <= len(lib):
            die(f"no paper number {n}; literature.jsonl has {len(lib)}")
    return [lib[n - 1] for n in numbers]


def lit_show(a: argparse.Namespace) -> None:
    for n, p in zip(a.numbers, pick(a.numbers), strict=True):
        names = p.get("authors") or []
        who = ", ".join(names[:3]) + (" et al." if len(names) > 3 else "")
        ident = p.get("doi") or p.get("arxiv_id") or p.get("pmid") or "no id"
        src = p.get("source") or "?"
        print(f"[{n}] {p['title']}\n{who} | {(p.get('first_published') or '?')[:4]} | {p.get('venue')} | {ident} | src:{src}")
        print((p.get("abstract") or "(no abstract)")[: a.chars] + "\n")


def _add_papers_to_refs(papers: list[dict[str, Any]]) -> None:
    refs = load("refs.json", [])
    for p in papers:
        doi = p.get("doi") or (f"10.48550/arXiv.{p['arxiv_id']}" if p.get("arxiv_id") else None)
        same = [r for r in refs if (doi and r.get("DOI") == doi) or fold(r["title"]) == fold(p["title"])]
        if same:
            print(f"already there: {same[0]['id']}")
            continue
        year = (p.get("first_published") or "")[:4]
        family = (p.get("authors") or ["anon"])[0].split()[-1]
        base = (re.sub(r"[^a-z0-9]", "", fold(family)) or "ref") + year
        base = base if base[0].isalpha() else "ref" + base
        key, i = base, 0
        while any(r["id"] == key for r in refs):
            i += 1
            key = f"{base}{chr(96 + i)}"
        ref: dict[str, Any] = {"id": key, "type": "article-journal", "title": p["title"]}
        ref["author"] = [
            {"given": " ".join(n.split()[:-1]), "family": n.split()[-1]} for n in p.get("authors") or [] if n.split()
        ]
        if year and year.isdigit():
            ref["issued"] = {"date-parts": [[int(year)]]}
        if p.get("venue"):
            ref["container-title"] = p["venue"]
        if doi:
            ref["DOI"] = doi
        if p.get("pmid"):
            ref["PMID"] = p["pmid"]
        refs.append(ref)
        print(f"added {key}: {p['title'][:90]}")
    save("refs.json", refs)


def lit_add(a: argparse.Namespace) -> None:
    _add_papers_to_refs(pick(a.numbers))


# ---------------------------------------------------------------- checks


def cited(text: str) -> list[str]:
    return [k.split(",")[0].strip()[1:] for m in CITE_RE.finditer(text) for k in m.group(1).split(";")]


def sentences(text: str) -> list[str]:
    """Split into sentences without breaking inside a citation such as [@key, p. 6]."""
    masked = CITE_RE.sub(lambda m: m.group(0).replace(" ", "\0"), " ".join(text.split()))
    return [s.replace("\0", " ") for s in re.split(r"(?<=[.!?])\s+(?=[^\s\[])", masked) if s.strip()]


def note_sections() -> dict[str, str]:
    parts = re.split(r"^##\s+(\S+).*$", read("notes.md"), flags=re.M)
    return dict(zip(parts[1::2], parts[2::2], strict=False))


def similar(a: str, b: str) -> float:
    def norm(s: str) -> str:
        return " ".join(re.findall(r"\w+", fold(re.sub(r"<[^>]+>", "", s))))

    x, y = norm(a), norm(b)
    if min(len(x), len(y)) > 20 and (x.startswith(y) or y.startswith(x)):
        return 1.0  # registry entry with or without the subtitle
    return difflib.SequenceMatcher(None, x, y).ratio()


def registry(ref: dict[str, Any]) -> list[Issue]:
    """Resolve a reference at doi.org, or by title at Crossref -> OpenAlex -> Semantic Scholar."""
    key, doi = ref["id"], ref.get("DOI")
    try:
        if doi:
            quoted = urllib.parse.quote(doi, safe="/")
            meta = http(f"https://doi.org/{quoted}", accept="application/vnd.citationstyles.csl+json")
        else:
            q = urllib.parse.urlencode({"query.bibliographic": ref["title"], "rows": 3})
            items = http(f"https://api.crossref.org/works?{q}")["message"]["items"]
            hits = [i for i in items if similar(ref["title"], (i.get("title") or [""])[0]) >= 0.9]
            if hits:
                return [("WARN", f"{key}: no DOI; probably {hits[0]['DOI']}. Confirm and add it to refs.json")]
            # Fallback 1: OpenAlex
            try:
                oa = lit_engine.lookup_openalex_by_title(ref["title"])
                if oa and similar(ref["title"], oa["title"]) >= 0.9:
                    ident = oa.get("doi") or (f"10.48550/arXiv.{oa['arxiv_id']}" if oa.get("arxiv_id") else oa.get("openalex_id"))
                    return [("WARN", f"{key}: no DOI; matched on OpenAlex ({ident}). Confirm and add DOI to refs.json")]
            except Exception:  # noqa: BLE001
                pass
            # Fallback 2: Semantic Scholar
            try:
                s2 = lit_engine.lookup_s2_by_title(ref["title"])
                if s2 and similar(ref["title"], s2["title"]) >= 0.9:
                    ident = s2.get("doi") or (f"10.48550/arXiv.{s2['arxiv_id']}" if s2.get("arxiv_id") else s2.get("s2_id"))
                    return [("WARN", f"{key}: no DOI; matched on Semantic Scholar ({ident}). Confirm and add DOI to refs.json")]
            except Exception:  # noqa: BLE001
                pass
            return [("WARN", f"{key}: UNVERIFIED, no DOI and no Crossref/OpenAlex/S2 title match; confirm by hand")]
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return [("ERROR", f"{key}: DOI {doi} does not exist")]
        return [("WARN", f"{key}: UNVERIFIED (HTTP {exc.code})")]
    except (urllib.error.URLError, OSError, ValueError, KeyError) as exc:
        return [("WARN", f"{key}: UNVERIFIED ({type(exc).__name__})")]

    title = meta.get("title") or ""
    title = title[0] if isinstance(title, list) and title else str(title)
    if similar(ref["title"], title) < 0.8:
        return [("ERROR", f"{key}: DOI {doi} belongs to another title: {title[:100]}")]
    for field in ("author", "container-title", "volume", "issue", "page", "publisher", "issued"):
        if meta.get(field):
            ref[field] = meta[field]
    out: list[Issue] = []
    if not doi.lower().startswith("10.48550/"):
        try:
            msg = http(f"https://api.crossref.org/works/{urllib.parse.quote(doi, safe='')}")["message"]
            kinds = {u.get("type", "") for u in msg.get("updated-by", [])}
            if any("retract" in k or "withdraw" in k for k in kinds):
                out.append(("ERROR", f"{key}: retraction notice registered for {doi}"))
        except (urllib.error.URLError, OSError, ValueError, KeyError):
            out.append(("WARN", f"{key}: retraction status not checked"))
    ref["custom"] = {"verified": time.strftime("%Y-%m-%d")}
    return out


def draft_sentences() -> list[tuple[int, str]]:
    """Yield (line_number, sentence) pairs from draft.md."""
    out: list[tuple[int, str]] = []
    for lineno, line in enumerate(read("draft.md").splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        out += [(lineno, sent) for sent in sentences(line)]
    return out


def check_citations(online: bool) -> list[Issue]:
    refs = load("refs.json", [])
    draft_text = read("draft.md")
    by_key, used, notes = {r["id"]: r for r in refs}, set(cited(draft_text)), note_sections()
    out: list[Issue] = [("ERROR", f"[@{k}] is not in refs.json") for k in sorted(used - set(by_key))]
    prose = re.sub(r"^```.*?^```|`[^`\n]*`", " ", CITE_RE.sub(" ", draft_text), flags=re.M | re.S)
    for k in sorted(set(BARE_CITE_RE.findall(prose))):
        out.append(("ERROR", f"{k} is not checked in this form; write [{k}] or [{k}, p. 6]"))
    abstract_only: set[str] = set()
    for k in sorted(used & set(by_key)):
        body = notes.get(k, "")
        m = re.search(r"^read:\s*(\w+)", body, re.M)
        if not m:
            out.append(("WARN", f"{k}: cited, but notes.md does not say whether it was read"))
        elif m.group(1).lower() != "fulltext":
            abstract_only.add(k)
            out.append(("WARN", f"{k}: cited from the abstract only"))
        elif not LOCATOR_RE.search(body):
            out.append(("WARN", f"{k}: read as fulltext, but notes.md has no locator (loc:, p., Sec., Table, Fig.)"))

    if abstract_only:
        for lineno, sent in draft_sentences():
            hit_keys = [k for k in cited(sent) if k in abstract_only]
            if hit_keys and ABSTRACT_OVERCLAIM_RE.search(sent):
                out.append(
                    (
                        "WARN",
                        f"line {lineno}: {', '.join(hit_keys)} is abstract-only but cited with specific metrics/methods/limits",
                    )
                )

    unused = sorted(set(by_key) - used)
    if used and unused:
        out.append(("INFO", "in refs.json but not cited: " + ", ".join(unused)))
    if online:
        with ThreadPoolExecutor(max_workers=4) as pool:
            for found in pool.map(registry, [r for r in refs if r["id"] in used]):
                out += found
        if used:
            save("refs.json", refs)
    return out


_KEY_TOKEN_RE = re.compile(r"`(" + KEY + r")`")
_KEY_ONLY_SPAN_RE = re.compile(
    r"^\s*(?:[*_]*`" + KEY + r"`[*_]*(?:\s*[,;/]\s*|\s+and\s+)?)+$",
    re.I,
)
_LEADING_KEYS_RE = re.compile(
    r"^\s*((?:[*_]*`" + KEY + r"`[*_]*(?:\s*[,;/]\s*|\s+and\s+)?)+)",
    re.I,
)


def _parse_planned_keys() -> tuple[list[str], list[Issue]]:
    """Extract pre-registered confirmatory keys and flag any backticked line that yields no key."""
    keys: list[str] = []
    issues: list[Issue] = []
    seen: set[str] = set()

    def add(found: list[str]) -> None:
        for k in found:
            if k not in seen:
                seen.add(k)
                keys.append(k)

    plan_json = load("results/plan.json", {})
    if isinstance(plan_json, dict) and isinstance(plan_json.get("planned_keys"), list):
        add([k for k in plan_json["planned_keys"] if isinstance(k, str) and re.fullmatch(KEY, k)])

    method_text = read("method.md")
    m = re.search(r"^##\s+Planned\s+keys\b[^\n]*\n(.*?)(?=^##\s|\Z)", method_text, re.I | re.M | re.S)
    if not m:
        return keys, issues

    for line in m.group(1).splitlines():
        s = line.strip()
        if not s or re.fullmatch(r"[\|\s:-]+", s):
            continue
        if re.match(r"^\W*none:[ \t]*\w", s, re.I):
            continue
        cands: list[str] = []
        if s.startswith("|"):
            cells = [c.strip() for c in s.removeprefix("|").removesuffix("|").split("|")]
            for cell in cells:
                if _KEY_ONLY_SPAN_RE.fullmatch(cell):
                    cands.extend(_KEY_TOKEN_RE.findall(cell))
        else:
            body = re.sub(r"^\s*(?:[-*+]|\d+[.)])\s+", "", s)
            sep_m = re.search(r":|\s+[—–-]\s+", body)
            if sep_m:
                left = body[: sep_m.start()].strip()
                right = body[sep_m.end() :].strip()
                if "`" in left:
                    cands = _KEY_TOKEN_RE.findall(left)
                elif lm := _LEADING_KEYS_RE.match(right):
                    cands = _KEY_TOKEN_RE.findall(lm.group(1))
            elif lm := _LEADING_KEYS_RE.match(body):
                cands = _KEY_TOKEN_RE.findall(lm.group(1))
        if cands:
            add(cands)
        elif "`" in s:
            issues.append(("ERROR", f"method.md Planned keys line has backticks but no readable key: {s[:80]}"))
    return keys, issues


def planned_keys() -> list[str]:
    """Extract pre-registered confirmatory keys from method.md (## Planned keys) and/or results/plan.json."""
    return _parse_planned_keys()[0]


def check_plan() -> list[Issue]:
    """method.md must pre-register keys, or say why there are none."""
    text = read("method.md")
    if not text.strip():
        return []
    keys, parse_issues = _parse_planned_keys()
    if parse_issues:
        return parse_issues
    if keys or re.search(r"^##\s+Planned\s+keys\b[^\n]*\n\W*none:[ \t]*\w.{7,}", text, re.I | re.M):
        return []
    return [("ERROR", "method.md has no '## Planned keys'; list them in backticks, or write 'none: <reason>'")]


def cell_error(value: float, src: Path, at: Any) -> str | None:
    """Compare value with the one cell that `at` names: {"row": 1 | {"col": "text"}, "col": "name"} or "a.b.0"."""
    try:
        if src.suffix in (".csv", ".tsv"):
            with src.open(encoding="utf-8-sig", newline="") as fh:
                rows = list(csv.DictReader(fh, delimiter="\t" if src.suffix == ".tsv" else ","))
            row = at["row"]
            if isinstance(row, dict):
                rows = [r for r in rows if all(r[c] == str(v) for c, v in row.items())]
                if len(rows) != 1:
                    return f"'at' matches {len(rows)} rows in {src}, expected 1"
                row = 1
            if row < 1:
                return "'at' row numbers start at 1"
            cell: Any = rows[row - 1][at["col"]]
        elif src.suffix == ".json":
            cell = json.loads(src.read_text(encoding="utf-8"))
            for part in str(at).split("."):
                cell = cell[int(part)] if isinstance(cell, list) else cell[part]
        else:
            return "'at' works only with .csv, .tsv and .json sources"
        x = float(str(cell).replace(",", "").rstrip("% "))
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        return f"'at' does not point to a number in {src} ({type(exc).__name__}: {exc})"
    decimals = len(repr(value).split(".")[1]) if "." in repr(value) and "e" not in repr(value) else 0
    tol = 0.5 * 10**-decimals + 1e-9
    return None if abs(x - value) <= tol or abs(x * 100 - value) <= tol else f"{value} but the cell in {src} holds {cell}"


def in_source(value: float, source: Path) -> bool:
    """True when the source file has a number that rounds to value (also as fraction versus percent)."""
    decimals = len(repr(value).split(".")[1]) if "." in repr(value) and "e" not in repr(value) else 0
    tol = 0.5 * 10**-decimals + 1e-9
    text = source.read_text(encoding="utf-8", errors="replace")
    cells: list[str] = []
    if source.suffix in (".csv", ".tsv"):
        for row in csv.reader(text.splitlines(), delimiter="\t" if source.suffix == ".tsv" else ","):
            cells += row
    else:
        cells = [text]
    for cell in cells:
        for tok in NUM_RE.findall(cell):
            try:
                x = float(tok.replace(",", ""))
            except ValueError:
                continue
            if abs(x - value) <= tol or abs(x * 100 - value) <= tol:
                return True
    return False


def readings(text: str) -> list[float]:
    """Numbers in text under both conventions: 12,000.5 and 12.000,5."""
    out = []
    for tok in re.findall(r"-?\d[\d.,]*", text.replace("\u2212", "-")):
        for t in (tok.replace(",", ""), tok.replace(".", "").replace(",", ".")):
            try:
                out.append(float(t.rstrip(".")))
            except ValueError:
                pass
    return out


def check_numbers(draft: bool = True) -> list[Issue]:
    values, out = load("results/values.json", {}), check_plan()
    unplaced: list[str] = []
    for pk in planned_keys():
        if pk not in values:
            out.append(("ERROR", f"planned key {pk!r} from method.md/plan.json is missing from results/values.json (report null results or log a deviation)"))
    for k, v in values.items():
        if not isinstance(v, dict) or not {"value", "text", "source"} <= set(v):
            out.append(("ERROR", f"{k}: needs value, text and source"))
            continue
        src = Path(v["source"])
        if not src.is_file() or src.as_posix() == "results/values.json":
            out.append(("ERROR", f"{k}: source {src} is not a usable file"))
        elif isinstance(v["value"], (int, float)):
            if v.get("at") is not None:
                if err := cell_error(v["value"], src, v["at"]):
                    out.append(("ERROR", f"{k}: {err}"))
            elif src.suffix in (".csv", ".tsv", ".json"):
                unplaced.append(k)
            if v.get("at") is None and not in_source(v["value"], src):
                out.append(("ERROR", f"{k}: {v['value']} does not occur in {src}"))
            shown = readings(str(v["text"]))
            if shown and not any(abs(s - v["value"]) < 1e-9 or abs(s - v["value"] * 100) < 1e-6 for s in shown):
                out.append(("WARN", f"{k}: text {v['text']!r} differs from value {v['value']}"))
    if unplaced:
        out.append(("WARN", f"no 'at' cell, so a wrong cell would go unnoticed: {', '.join(unplaced)}"))
    text = read("draft.md")
    if not draft or not text.strip():
        return out
    shown_keys = set(VALUE_RE.findall(text))
    for pk in planned_keys():
        if pk in values and pk not in shown_keys:
            out.append(("ERROR", f"planned key {pk!r} is never reported in draft.md; report it as {{{{{pk}}}}}, also when null"))
    out += [("ERROR", f"{{{{{k}}}}} is not in values.json") for k in sorted(set(VALUE_RE.findall(text)) - set(values))]
    out += [("ERROR", f"line {n}: {ln.strip()[:90]}") for n, ln in enumerate(text.splitlines(), 1) if "[MISSING" in ln]
    label = r"(?:Table|Figure|Fig\.|Section|Eq\.|Equation|Appendix|Bảng|Hình|Mục|Phần|Phụ lục|Công thức)\s*[\d.]+"
    strip = re.compile(r"`[^`]*`|\$[^$]*\$|!?\]\([^)]*\)|https?://\S+|\b(?:19|20)\d\d\b|" + label, re.I)
    fenced = False
    for n, line in enumerate(text.splitlines(), 1):
        if line.startswith("```"):
            fenced = not fenced
        if fenced or line.startswith("#"):
            continue
        bare = strip.sub(" ", CITE_RE.sub(" ", VALUE_RE.sub(" ", line)))
        bare = re.sub(r"^\s*\d+\.\s", " ", bare)
        found = [t for t in re.findall(r"(?<![\w.-])\d[\d.,]*%?", bare) if t.rstrip(".,") not in set("0123456789")]
        if found:
            out.append(("WARN", f"line {n}: typed by hand: {', '.join(t.rstrip('.,') for t in found)}"))
    return out


def check_claims() -> list[Issue]:
    """Flag causal, certain or priority wording anywhere in the draft, not only in revisions."""
    out: list[Issue] = []
    for n, sent in draft_sentences():
        hits = [
            m.group(0)
            for m in _strong_claim_matches(sent)
            if not re.search(r"\b(?:not|cannot|never|no evidence|không)\b[\w\s]{0,20}$", sent[: m.start()], re.I)
        ]
        if hits:
            out.append(("WARN", f"line {n}: strong wording ({', '.join(hits)}); does the design in method.md allow it?"))
    return out


def shingles(text: str, n: int = 8) -> dict[str, int]:
    words = re.findall(r"\w+", fold(text))
    return {" ".join(words[i : i + n]): i for i in range(len(words) - n + 1)}


def check_overlap() -> list[Issue]:
    sources = {f"abstract: {p['title'][:60]}": p.get("abstract") or "" for p in library()}
    for f in sorted(Path("sources").rglob("*")) if Path("sources").is_dir() else []:
        if f.suffix.lower() in (".txt", ".md"):
            sources[f.as_posix()] = f.read_text(encoding="utf-8", errors="replace")
        elif f.is_file() and not f.with_suffix(".txt").exists():
            sources.setdefault("skipped", "")
            sources["skipped"] += f" {f.name}"
    skipped = sources.pop("skipped", "")
    out: list[Issue] = [("WARN", f"not compared, convert to .txt first:{skipped}")] if skipped else []
    index: dict[str, str] = {}
    for name, body in sources.items():
        for s in shingles(body):
            index.setdefault(s, name)
    for n, para in enumerate(re.split(r"\n\s*\n", read("draft.md")), 1):
        hits: dict[str, list[str]] = {}
        for s in shingles(re.sub(r'"[^"]*"|“[^”]*”', " ", CITE_RE.sub(" ", para))):
            if s in index:
                hits.setdefault(index[s], []).append(s)
        for name, runs in hits.items():
            out.append(("WARN", f'paragraph {n}: {len(runs) + 7} shared words with {name}: "{runs[0]} ..."'))
    out.append(("INFO", f"compared with {len(sources)} stored texts; this is not a plagiarism test"))
    return out


def check_review(final: bool = True) -> list[Issue]:
    text, out = read("review.md"), list[Issue]()
    if not text:
        return [("INFO", "no review.md yet")]
    m = re.search(r"^\W*Decision\W+(Accept|Minor|Major|Reject)\b", text, re.M | re.I)
    if not m:
        out.append(("ERROR", "review.md has no line 'Decision: Accept|Minor|Major|Reject'"))
    elif m.group(1).lower() == "reject":
        out.append(("ERROR", "decision is Reject; reopen an earlier gate"))
    for line in text.splitlines():
        cells = [c.strip().strip("*") for c in line.strip().strip("|").split("|")]
        if not re.fullmatch(r"R\d+", cells[0]):
            continue
        if len(cells) != 6:
            out.append(("ERROR", f"{cells[0]}: expected 6 columns, found {len(cells)}"))
            continue
        severity, status = cells[1].lower(), cells[5].lower()
        if severity not in ("critical", "major", "minor") or status not in CLOSED | {"open", "partly"}:
            out.append(("ERROR", f"{cells[0]}: unknown severity or status '{cells[1]}' / '{cells[5]}'"))
        elif final and status not in CLOSED:
            level = "WARN" if severity == "minor" else "ERROR"
            out.append((level, f"{cells[0]} ({cells[1]}) is {status}: {cells[3][:80]}"))
    return out


def checklist_items() -> tuple[str, list[str]]:
    """Name and item titles of the reporting checklist declared in brief.md."""
    m = re.search(r"^\W*checklist\W+([\w-]+)", read("brief.md"), re.I | re.M)
    name = m.group(1).lower() if m else "none"
    if name in ("none", "other"):
        return "none", []
    body = read(str(Path(_SCRIPT_DIR).parent / "checklists" / f"{name}.md"))
    return name, re.findall(r"^- \*\*(.+?):?\*\*", body, re.M)


def names_evidence(text: str) -> bool:
    """True when the text names a file in the paper folder or a key in values.json."""
    values = load("results/values.json", {})
    return any(k in values for k in VALUE_RE.findall(text)) or any(
        Path(t).is_file() for t in re.findall(r"[\w./-]+\.\w+", text)
    )


def cmd_audit(a: argparse.Namespace) -> None:
    if read("audit.md").strip():
        die("audit.md already exists; edit it")
    name, items = checklist_items()
    rows = [f"| {k} | {v} | | |" for k, v in AUDIT_NAMES.items()]
    rows += [f"| C{i} | {t} | | |" for i, t in enumerate(items, 1)]
    head = "| ID | Item | Status | Evidence |\n|---|---|---|---|\n"
    Path("audit.md").write_text(head + "\n".join(rows) + "\n\n## Accepted warnings\n", encoding="utf-8")
    print(f"Wrote audit.md: {len(rows)} rows to fill (checklist: {name})")


def check_audit(required: bool = False) -> list[Issue]:
    """Validate the 7-mode AI research failure checklist (Lu et al., 2026) in audit.md."""
    text = read("audit.md")
    if not text.strip():
        return [("ERROR", "audit.md is missing (required before Gate 6 freeze)")] if required else [("INFO", "no audit.md yet")]
    found: dict[str, tuple[str, str]] = {}
    answers: dict[str, tuple[str, str]] = {}
    out: list[Issue] = []
    for line in text.splitlines():
        cells = [c.strip().strip("*") for c in line.strip().removeprefix("|").removesuffix("|").split("|")]
        if re.fullmatch(r"C\d+", cells[0], re.I) and len(cells) >= 4:
            answers[cells[0].upper()] = (cells[2].lower(), cells[3])
            continue
        if not re.fullmatch(r"M[1-7]", cells[0], re.I):
            continue
        mode = cells[0].upper()
        if len(cells) < 4:
            out.append(("ERROR", f"{mode}: expected at least 4 columns (Mode | Failure | Status | Evidence/Reason)"))
            continue
        status = cells[2].lower()
        evidence = cells[3].strip()
        if status not in AUDIT_STATUSES:
            out.append(("ERROR", f"{mode}: invalid status {cells[2]!r}; use CLEAR, SUSPECTED, N/A, or OVERRIDDEN"))
            continue
        found[mode] = (status, evidence)
        if status == "suspected":
            out.append(("ERROR", f"{mode} is SUSPECTED: resolve before freezing ({evidence[:80]})"))
        elif status == "overridden" and len(evidence) < 8:
            out.append(("ERROR", f"{mode} is OVERRIDDEN but lacks author reasoning in Evidence/Reason"))
        elif status == "clear" and not names_evidence(evidence):
            out.append(("ERROR", f"{mode} is CLEAR but names no existing file or {{{{key}}}} as evidence"))
        elif status == "n/a" and (mode in ("M2", "M4", "M7") or len(evidence) < 8):
            out.append(("ERROR", f"{mode}: N/A needs a reason and is allowed only for M1, M3, M5, M6"))
    missing_modes = [m for m in AUDIT_MODES if m not in found]
    if missing_modes:
        out.append(("ERROR", f"audit.md is missing failure modes: {', '.join(missing_modes)}"))
    name, items = checklist_items()
    if name != "none" and not items:
        out.append(("ERROR", f"brief.md declares an unknown checklist: {name}"))
    bad = [
        f"C{i} {t}"
        for i, t in enumerate(items, 1)
        if (got := answers.get(f"C{i}", ("", "")))[0] not in ("reported", "n/a") or len(got[1]) < 4
    ]
    if bad:
        out.append(("ERROR", f"checklist {name}: answer REPORTED + where, or N/A + reason, for: {'; '.join(bad)}"))
    return out


def _image_dimensions(path: Path) -> tuple[int, int] | None:
    """Read pixel width & height of PNG/JPEG/GIF files using stdlib only."""
    try:
        data = path.read_bytes()[:65536]
    except OSError:
        return None
    if len(data) >= 24 and data[:8] == b"\x89PNG\r\n\x1a\n":
        w, h = struct.unpack(">II", data[16:24])
        return int(w), int(h)
    if len(data) >= 10 and data[:6] in (b"GIF87a", b"GIF89a"):
        w, h = struct.unpack("<HH", data[6:10])
        return int(w), int(h)
    if len(data) >= 4 and data[:2] == b"\xff\xd8":
        i = 2
        while i + 3 < len(data):
            while i < len(data) and data[i] != 0xFF:
                i += 1
            while i < len(data) and data[i] == 0xFF:
                i += 1
            if i >= len(data):
                break
            marker = data[i]
            i += 1
            if marker in (0xD8, 0xD9, 0x01) or 0xD0 <= marker <= 0xD7:
                continue
            if marker in (0xC0, 0xC1, 0xC2, 0xC3):
                if i + 7 <= len(data):
                    h, w = struct.unpack(">HH", data[i + 3 : i + 7])
                    return int(w), int(h)
                break
            if i + 2 > len(data):
                break
            seg_len = struct.unpack(">H", data[i : i + 2])[0]
            if seg_len < 2:
                break
            i += seg_len
    return None


def check_figures() -> list[Issue]:
    draft_text = read("draft.md")
    refs: list[str] = []
    for m in FIG_MD_RE.finditer(draft_text):
        p = m.group(1).strip()
        if not p.startswith(("http://", "https://")):
            refs.append(p)
    for m in FIG_TEX_RE.finditer(draft_text):
        refs.append(m.group(1).strip())

    out: list[Issue] = []
    seen_files: set[Path] = set()
    for raw in refs:
        p = Path(raw)
        if not p.is_file():
            out.append(("ERROR", f"referenced figure {raw!r} does not exist"))
            continue
        resolved = p.resolve()
        seen_files.add(resolved)
        if p.stat().st_size == 0:
            out.append(("ERROR", f"figure {raw!r} is empty (0 bytes)"))
            continue
        dims = _image_dimensions(p)
        if dims and dims[0] < 400:
            out.append(("WARN", f"figure {raw!r} is low resolution ({dims[0]}x{dims[1]}px); inspect legibility"))

    fig_dir = Path("figures")
    if fig_dir.is_dir():
        for f in sorted(fig_dir.rglob("*")):
            if f.is_file() and f.name != ".gitkeep" and f.resolve() not in seen_files and draft_text.strip():
                out.append(("INFO", f"unused file in figures/: {f.as_posix()}"))
    return out


def audit_diff_lines(old_lines: list[str], new_lines: list[str]) -> list[Issue]:
    """Detect silent claim-strength escalation, lost hedges, or dropped {{keys}} in revision diffs."""
    out: list[Issue] = []
    diff = list(difflib.unified_diff(old_lines, new_lines, lineterm="", n=0))
    removed_block: list[str] = []
    added_block: list[str] = []

    def analyze_hunk() -> None:
        if not removed_block and not added_block:
            return
        rem_text = " ".join(removed_block)
        add_text = " ".join(added_block)

        rem_strong = {m.group(0).lower() for m in _strong_claim_matches(rem_text)}
        for line in added_block:
            for m in _strong_claim_matches(line):
                phrase = m.group(0).lower()
                if phrase not in rem_strong:
                    out.append(("WARN", f"claim-strength escalation (+): '{m.group(0)}' in \"{line.strip()[:90]}\""))

        if removed_block and added_block:
            rem_hedges = _hedge_terms(rem_text)
            add_hedges = _hedge_terms(add_text)
            if rem_hedges and not add_hedges:
                out.append(
                    (
                        "WARN",
                        f"lost hedge ({', '.join(sorted(rem_hedges))}) in revised passage: \"{added_block[0].strip()[:85]}\"",
                    )
                )

        rem_keys = set(VALUE_RE.findall(rem_text))
        add_keys = set(VALUE_RE.findall(add_text))
        for dropped in sorted(rem_keys - add_keys):
            out.append(("WARN", f"removed value placeholder {{{{{dropped}}}}} in revision (verify no null result dropped)"))

    for line in diff:
        if line.startswith(("@@", "---", "+++")):
            analyze_hunk()
            removed_block, added_block = [], []
        elif line.startswith("-"):
            removed_block.append(line[1:])
        elif line.startswith("+"):
            added_block.append(line[1:])
    analyze_hunk()
    return out


def latest_snapshot() -> Path | None:
    snaps = sorted(Path("build").glob("draft.r*.md"), key=lambda p: int(re.findall(r"\d+", p.name)[0]))
    return snaps[-1] if snaps else None


def check_diff_drift() -> list[Issue]:
    snap = latest_snapshot()
    if snap is None or not read("draft.md").strip():
        return []
    old = snap.read_text(encoding="utf-8").splitlines()
    new = read("draft.md").splitlines()
    return audit_diff_lines(old, new)


def report(issues: list[Issue], cap: int = 0) -> bool:
    """Print issues; with a cap, long runs of warnings from one check are cut short, errors never."""
    seen: dict[str, int] = {}
    for level, msg in issues:
        check = msg.split(":")[0]
        if cap and level != "ERROR":
            seen[check] = seen.get(check, 0) + 1
            if seen[check] > cap:
                continue
        print(f"{level:5} {msg}")
    for check, n in seen.items():
        if n > cap:
            print(f"WARN  {check}: {n - cap} more; see them with: check --all")
    return any(level == "ERROR" for level, _ in issues)


def run_checks(online: bool, require_audit: bool = False) -> list[Issue]:
    parts = {
        "citations": check_citations(online),
        "numbers": check_numbers(),
        "claims": check_claims(),
        "figures": check_figures(),
        "overlap": check_overlap(),
        "review": check_review(),
        "audit": check_audit(required=require_audit),
        "diff": check_diff_drift(),
    }
    out = [(lv, f"{name}: {msg}") for name, issues in parts.items() for lv, msg in issues]
    if not online:
        out.append(("INFO", "citations: existence not checked; use --online"))
    return out


def cmd_check(a: argparse.Namespace) -> None:
    issues = run_checks(a.online, require_audit=a.require_audit)
    failed = report(issues, cap=0 if a.all else 10)
    counts = {lv: sum(i[0] == lv for i in issues) for lv in ("ERROR", "WARN")}
    print(f"{counts['ERROR']} errors, {counts['WARN']} warnings")
    sys.exit(1 if failed else 0)


def cmd_numbers(a: argparse.Namespace) -> None:
    issues = check_numbers(draft=False)
    failed = report(issues)
    print(f"{len(load('results/values.json', {}))} values checked ({len(planned_keys())} planned keys)")
    sys.exit(1 if failed else 0)


def cmd_figures(a: argparse.Namespace) -> None:
    issues = check_figures()
    failed = report(issues)
    fig_dir = Path("figures")
    files = sorted(f for f in fig_dir.rglob("*") if f.is_file() and f.name != ".gitkeep") if fig_dir.is_dir() else []
    print(f"\nFigures in figures/ ({len(files)}):")
    for f in files:
        dims = _image_dimensions(f)
        dim_str = f" {dims[0]}x{dims[1]}px" if dims else ""
        print(f"  - {f.as_posix()} ({f.stat().st_size} bytes{dim_str})")
    print(
        "\nVisual audit checklist (inspect each image directly):\n"
        "  1. Axes labeled with clear units and readable font size\n"
        "  2. No overlapping labels, clipped legends, or unreadable colors\n"
        "  3. Error bars defined in caption (SD, SE, or 95% CI) with sample size n\n"
        "  4. Y-axis scale does not distort effect magnitude\n"
        "  5. Plotted numbers match results/values.json\n"
        "  6. Caption stands alone with one clear takeaway"
    )
    sys.exit(1 if failed else 0)


def cmd_pairs(a: argparse.Namespace) -> None:
    notes = note_sections()
    for para in re.split(r"\n\s*\n", read("draft.md")):
        for sent in sentences(para):
            if keys := cited(sent):
                tags = []
                for k in keys:
                    m = re.search(r"^read:\s*(\w+)", notes.get(k, ""), re.M)
                    rd = m.group(1) if m else "unread"
                    tags.append(f"{k}[{rd}]")
                print(f"{', '.join(tags)}\t{sent}")


def cmd_snapshot(a: argparse.Namespace) -> None:
    if not read("draft.md").strip():
        die("draft.md is empty")
    n = len(list(Path("build").glob("draft.r*.md"))) + 1
    Path("build").mkdir(exist_ok=True)
    shutil.copy("draft.md", f"build/draft.r{n}.md")
    print(f"Saved build/draft.r{n}.md")


def cmd_diff(a: argparse.Namespace) -> None:
    snap = latest_snapshot()
    if snap is None:
        die("no snapshot; run snapshot before revising")
    old, new = snap.read_text(encoding="utf-8").splitlines(), read("draft.md").splitlines()
    if not a.audit_only:
        print("\n".join(difflib.unified_diff(old, new, snap.name, "draft.md", lineterm="", n=1)) or "No changes.")
    drift_issues = audit_diff_lines(old, new)
    if drift_issues:
        print("\n--- Claim-strength & value drift audit ---")
        report(drift_issues)
    elif a.audit_only:
        print("No claim-strength or value drift flags.")


# ---------------------------------------------------------------- output


def names(ref: dict[str, Any]) -> list[dict[str, str]]:
    return list(ref.get("author") or [{"literal": ref["title"][:40]}])


def year(ref: dict[str, Any]) -> str:
    parts = (ref.get("issued") or {}).get("date-parts") or [[None]]
    return str(parts[0][0]) if parts[0] and parts[0][0] else "n.d."


def fill_values(text: str) -> str:
    values = load("results/values.json", {})

    def one(m: re.Match[str]) -> str:
        if m.group(1) not in values:
            die(f"{{{{{m.group(1)}}}}} is not in values.json")
        return str(values[m.group(1)]["text"])

    return VALUE_RE.sub(one, text)


def render_md() -> Path:
    text = fill_values(read("draft.md"))
    refs = {r["id"]: r for r in load("refs.json", [])}

    def short(k: str) -> str:
        if k not in refs:
            die(f"[@{k}] is not in refs.json")
        fam = [n.get("family") or n.get("literal") or n.get("name") or "?" for n in names(refs[k])]
        who = fam[0] if len(fam) == 1 else f"{fam[0]} & {fam[1]}" if len(fam) == 2 else f"{fam[0]} et al."
        return f"{who}, {year(refs[k])}"

    keys = sorted(set(cited(text)))

    def one(part: str) -> str:
        key, _, loc = part.strip()[1:].partition(",")
        return short(key.strip()) + (f", {loc.strip()}" if loc.strip() else "")

    text = CITE_RE.sub(lambda m: "(" + "; ".join(map(one, m.group(1).split(";"))) + ")", text)
    entries = []
    for k in keys:
        r = refs[k]
        people = [", ".join(x for x in (n.get("family") or n.get("literal"), n.get("given")) if x) for n in names(r)]
        venue = r.get("container-title") or r.get("publisher") or ""
        venue = venue[0] if isinstance(venue, list) else venue
        link = f" https://doi.org/{r['DOI']}" if r.get("DOI") else ""
        entries.append(f"- {'; '.join(people)} ({year(r)}). {r['title'].rstrip('.')}. {venue}.{link}")
    if entries:
        text = text.rstrip() + "\n\n# References\n\n" + "\n".join(sorted(entries, key=fold)) + "\n"
    out = Path("build/paper.md")
    out.parent.mkdir(exist_ok=True)
    out.write_text(text, encoding="utf-8")
    return out


def cmd_build(a: argparse.Namespace) -> None:
    print(f"Wrote {render_md()}")


def cmd_export(a: argparse.Namespace) -> None:
    st = state()
    if "6" not in st["gates"]:
        die("content is not frozen; gate 6 comes first")
    if changed := drift(st):
        die("files changed since approval:\n  " + "\n  ".join(changed))
    if a.to == "md":
        print(f"Wrote {render_md()}")
        return
    if not shutil.which("pandoc"):
        die("pandoc is not installed. Install it, or use --to md.")
    src = Path("build/pandoc.md")
    src.parent.mkdir(exist_ok=True)
    src.write_text(fill_values(read("draft.md")), encoding="utf-8")
    cmd = ["pandoc", str(src), "--citeproc", "--bibliography", "refs.json", "-s", "-o", f"build/paper.{a.to}"]
    cmd += ["--csl", a.csl] if a.csl else []
    cmd += ["--reference-doc", a.reference_doc] if a.reference_doc else []
    cmd += ["--pdf-engine", a.engine] if a.to == "pdf" else []
    if subprocess.run(cmd, check=False).returncode:
        die("pandoc failed")
    print(f"Wrote build/paper.{a.to}")


def main() -> None:
    ap = argparse.ArgumentParser(prog="rp.py", description=__doc__)
    ap.add_argument("-C", dest="root", default=".", help="paper folder")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def add(name: str, fn: Any, parent: Any = sub) -> argparse.ArgumentParser:
        p: argparse.ArgumentParser = parent.add_parser(name)
        p.set_defaults(fn=fn)
        return p

    p = add("init", cmd_init)
    p.add_argument("folder")
    p.add_argument("--title", required=True)
    p = add("approve", cmd_approve)
    p.add_argument("gate", type=int, choices=range(1, 8))
    p.add_argument("--note", required=True, help="what the user said")
    p = add("reopen", cmd_reopen)
    p.add_argument("gate", type=int, choices=range(1, 8))
    p.add_argument("--why", required=True)
    p = add("check", cmd_check)
    p.add_argument("--online", action="store_true")
    p.add_argument("--all", action="store_true", help="print every warning")
    p.add_argument("--require-audit", action="store_true", help="require audit.md 7-mode table")
    p = add("diff", cmd_diff)
    p.add_argument("--audit-only", action="store_true", help="print only claim-strength and value drift warnings")
    for name, fn in (
        ("status", cmd_status),
        ("log", cmd_log),
        ("numbers", cmd_numbers),
        ("audit", cmd_audit),
        ("figures", cmd_figures),
        ("pairs", cmd_pairs),
        ("snapshot", cmd_snapshot),
        ("build", cmd_build),
    ):
        add(name, fn)
    p = add("export", cmd_export)
    p.add_argument("--to", choices=["md", "docx", "tex", "pdf"], default="md")
    p.add_argument("--csl")
    p.add_argument("--reference-doc")
    p.add_argument("--engine", default="xelatex")

    lit = sub.add_parser("lit").add_subparsers(dest="lit", required=True)
    p = add("search", lit_search, lit)
    p.add_argument("query")
    p.add_argument("--max", type=int, default=300)
    p.add_argument("--year-from", type=int)
    p.add_argument("--year-to", type=int)
    p.add_argument("--timeout", type=int, default=900)
    p.add_argument("--backend", choices=["auto", "direct", "arxivlm"], default="auto")
    p.add_argument("--sources", help="comma-separated sources for direct mode (arxiv,openalex,crossref,pubmed,s2)")
    p = add("pull", lit_pull, lit)
    p.add_argument("query_id")
    p.add_argument("--max", type=int, default=300)
    p = add("import", lit_import, lit)
    p.add_argument("file", help="path to .bib, .ris, or .jsonl export (Zotero/EndNote/Scopus)")
    p.add_argument("--add-refs", action="store_true", help="also add imported papers into refs.json")
    p = add("list", lit_list, lit)
    p.add_argument("--top", type=int, default=40)
    p.add_argument("--sort", choices=["rank", "year", "citations"], default="rank")
    p.add_argument("--query", type=int, help="only papers found by this query number")
    p.add_argument("--grep")
    p.add_argument("--since", type=int)
    p = add("show", lit_show, lit)
    p.add_argument("numbers", type=int, nargs="+")
    p.add_argument("--chars", type=int, default=1200)
    p = add("add", lit_add, lit)
    p.add_argument("numbers", type=int, nargs="+")

    a = ap.parse_args()
    if a.cmd != "init":
        for attr in ("file", "csl", "reference_doc"):
            val = getattr(a, attr, None)
            if isinstance(val, str) and val and not Path(val).is_absolute() and Path(val).exists():
                setattr(a, attr, str(Path(val).resolve()))
        if not Path(a.root).is_dir():
            die(f"no folder {a.root}")
        os.chdir(a.root)
    a.fn(a)


if __name__ == "__main__":
    main()
