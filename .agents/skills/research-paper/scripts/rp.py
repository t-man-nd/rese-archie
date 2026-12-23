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
import subprocess
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

STAGES = {1: "Discover", 2: "Design & data", 3: "Analyze", 4: "Draft", 5: "Review", 6: "Verify", 7: "Finalize"}
REQUIRED = {
    1: ["brief.md", "core.md", "notes.md", "refs.json"],
    2: ["method.md", "data_report.md"],
    3: ["results/values.json", "results/summary.md"],
    4: ["outline.md"],
    5: ["draft.md", "review.md"],
    6: ["draft.md", "refs.json", "review.md", "results/values.json"],
    7: ["process.md"],
}
LOCKS = {
    1: ["brief.md"],
    2: ["method.md", "data_report.md", "data/clean"],
    3: ["results"],
    4: ["outline.md"],
    5: [],
    6: ["draft.md", "refs.json", "results", "figures"],
    7: [],
}
API = os.environ.get("ARXIVLM_URL", "http://127.0.0.1:8000")
UA = "research-paper-skill/1.0"
KEY = r"[A-Za-z][\w:-]*"
VALUE_RE = re.compile(r"\{\{\s*(" + KEY + r")\s*\}\}")
CITE_RE = re.compile(r"\[(@" + KEY + r"(?:\s*;\s*@" + KEY + r")*)\]")
NUM_RE = re.compile(r"-?\d[\d,]*(?:\.\d+)?(?:[eE][-+]?\d+)?")
CLOSED = {"fixed", "rebutted", "limitation"}

Issue = tuple[str, str]  # (level, message)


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


def fold(text: str) -> str:
    text = unicodedata.normalize("NFD", text.lower().replace("đ", "d"))
    return "".join(c for c in text if not unicodedata.combining(c))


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
    if n == 3:
        issues = check_numbers(draft=False)
    elif n == 5:
        issues = [i for i in check_review(final=False) if i[0] == "ERROR"]
    elif n == 6:
        issues = run_checks(online=True)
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


def arxivlm(path: str, data: Any = None, timeout: float = 60) -> Any:
    try:
        return http(API + path, data, timeout=timeout)
    except urllib.error.HTTPError as exc:
        die(f"arxivLM answered {exc.code} for {path}: {exc.read().decode('utf-8', 'replace')[:300]}")
    except (urllib.error.URLError, OSError) as exc:
        die(
            f"cannot reach arxivLM at {API} ({exc}). In the arxivLM folder run:\n"
            "  docker compose -f infra/docker-compose.yml up -d db\n"
            "  uv run uvicorn arxivlm.api.main:app --host 127.0.0.1 --port 8000"
        )


def library() -> list[dict[str, Any]]:
    return [json.loads(line) for line in read("literature.jsonl").splitlines() if line.strip()]


def pull(query_id: str, limit: int) -> None:
    lib = library()
    seen = {p["id"] for p in lib}
    added, page, total = 0, 1, 0
    while (page - 1) * 200 < limit:
        res = arxivlm(f"/search/{query_id}/papers?page={page}&page_size=200")
        total = res["total"]
        for i, p in enumerate(res["items"]):
            if (page - 1) * 200 + i < limit and p["id"] not in seen:
                seen.add(p["id"])
                lib.append(p)
                added += 1
        if page * 200 >= total:
            break
        page += 1
    text = "".join(json.dumps(p, ensure_ascii=False) + "\n" for p in lib)
    Path("literature.jsonl").write_text(text, encoding="utf-8")
    print(f"{total} papers for this query, {added} new here, {len(lib)} in literature.jsonl")


def lit_search(a: argparse.Namespace) -> None:
    st = state()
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
    log(st, "search", f"{a.query} | query_id {qid} | {res['paper_count']} papers | version {res['latest_version']}")
    save("state.json", st)


def lit_pull(a: argparse.Namespace) -> None:
    pull(a.query_id, a.max)


def lit_list(a: argparse.Namespace) -> None:
    words = fold(a.grep or "").split()
    rows = []
    for i, p in enumerate(library(), 1):
        hay = fold(p["title"] + " " + (p.get("abstract") or ""))
        year = int((p.get("first_published") or "0")[:4])
        if all(w in hay for w in words) and year >= (a.since or 0):
            rows.append((i, year, p))
    if a.sort != "rank":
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
        print(f"[{n}] {p['title']}\n{who} | {(p.get('first_published') or '?')[:4]} | {p.get('venue')} | {ident}")
        print((p.get("abstract") or "(no abstract)")[: a.chars] + "\n")


def lit_add(a: argparse.Namespace) -> None:
    refs = load("refs.json", [])
    for p in pick(a.numbers):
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
        # arxivLM stores display names only; check --online replaces these with registry metadata.
        ref["author"] = [
            {"given": " ".join(n.split()[:-1]), "family": n.split()[-1]} for n in p.get("authors") or [] if n.split()
        ]
        if year:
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


# ---------------------------------------------------------------- checks


def cited(text: str) -> list[str]:
    return [k.strip()[1:] for m in CITE_RE.finditer(text) for k in m.group(1).split(";")]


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
    """Resolve a reference at doi.org, or by title at Crossref when it has no DOI."""
    key, doi = ref["id"], ref.get("DOI")
    try:
        if doi:
            quoted = urllib.parse.quote(doi, safe="/")
            meta = http(f"https://doi.org/{quoted}", accept="application/vnd.citationstyles.csl+json")
        else:
            q = urllib.parse.urlencode({"query.bibliographic": ref["title"], "rows": 3})
            items = http(f"https://api.crossref.org/works?{q}")["message"]["items"]
            hits = [i for i in items if similar(ref["title"], (i.get("title") or [""])[0]) >= 0.9]
            if not hits:
                return [("WARN", f"{key}: UNVERIFIED, no DOI and no Crossref title match; confirm by hand")]
            return [("WARN", f"{key}: no DOI; probably {hits[0]['DOI']}. Confirm and add it to refs.json")]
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


def check_citations(online: bool) -> list[Issue]:
    refs = load("refs.json", [])
    by_key, used, notes = {r["id"]: r for r in refs}, set(cited(read("draft.md"))), note_sections()
    out: list[Issue] = [("ERROR", f"[@{k}] is not in refs.json") for k in sorted(used - set(by_key))]
    for k in sorted(used & set(by_key)):
        m = re.search(r"^read:\s*(\w+)", notes.get(k, ""), re.M)
        if not m:
            out.append(("WARN", f"{k}: cited, but notes.md does not say whether it was read"))
        elif m.group(1) != "fulltext":
            out.append(("WARN", f"{k}: cited from the abstract only"))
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
    values, out = load("results/values.json", {}), list[Issue]()
    for k, v in values.items():
        if not isinstance(v, dict) or not {"value", "text", "source"} <= set(v):
            out.append(("ERROR", f"{k}: needs value, text and source"))
            continue
        src = Path(v["source"])
        if not src.is_file() or src.as_posix() == "results/values.json":
            out.append(("ERROR", f"{k}: source {src} is not a usable file"))
        elif isinstance(v["value"], (int, float)):
            if not in_source(v["value"], src):
                out.append(("ERROR", f"{k}: {v['value']} does not occur in {src}"))
            shown = readings(str(v["text"]))
            if shown and not any(abs(s - v["value"]) < 1e-9 or abs(s - v["value"] * 100) < 1e-6 for s in shown):
                out.append(("WARN", f"{k}: text {v['text']!r} differs from value {v['value']}"))
    if not draft:
        return out
    text = read("draft.md")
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


def report(issues: list[Issue]) -> bool:
    for level, msg in issues:
        print(f"{level:5} {msg}")
    return any(level == "ERROR" for level, _ in issues)


def run_checks(online: bool) -> list[Issue]:
    parts = {
        "citations": check_citations(online),
        "numbers": check_numbers(),
        "overlap": check_overlap(),
        "review": check_review(),
    }
    out = [(lv, f"{name}: {msg}") for name, issues in parts.items() for lv, msg in issues]
    if not online:
        out.append(("INFO", "citations: existence not checked; use --online"))
    return out


def cmd_check(a: argparse.Namespace) -> None:
    issues = run_checks(a.online)
    failed = report(issues)
    counts = {lv: sum(i[0] == lv for i in issues) for lv in ("ERROR", "WARN")}
    print(f"{counts['ERROR']} errors, {counts['WARN']} warnings")
    sys.exit(1 if failed else 0)


def cmd_numbers(a: argparse.Namespace) -> None:
    issues = check_numbers(draft=False)
    failed = report(issues)
    print(f"{len(load('results/values.json', {}))} values checked")
    sys.exit(1 if failed else 0)


def cmd_pairs(a: argparse.Namespace) -> None:
    for para in re.split(r"\n\s*\n", read("draft.md")):
        for sent in re.split(r"(?<=[.!?])\s+(?=[^\s\[])", " ".join(para.split())):
            if keys := cited(sent):
                print(f"{', '.join(keys)}\t{sent}")


def cmd_snapshot(a: argparse.Namespace) -> None:
    if not read("draft.md").strip():
        die("draft.md is empty")
    n = len(list(Path("build").glob("draft.r*.md"))) + 1
    Path("build").mkdir(exist_ok=True)
    shutil.copy("draft.md", f"build/draft.r{n}.md")
    print(f"Saved build/draft.r{n}.md")


def cmd_diff(a: argparse.Namespace) -> None:
    snaps = sorted(Path("build").glob("draft.r*.md"), key=lambda p: int(re.findall(r"\d+", p.name)[0]))
    if not snaps:
        die("no snapshot; run snapshot before revising")
    old, new = snaps[-1].read_text(encoding="utf-8").splitlines(), read("draft.md").splitlines()
    print("\n".join(difflib.unified_diff(old, new, snaps[-1].name, "draft.md", lineterm="", n=1)) or "No changes.")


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
    text = CITE_RE.sub(lambda m: "(" + "; ".join(short(k) for k in cited(m.group(0))) + ")", text)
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
    for name, fn in (
        ("status", cmd_status),
        ("log", cmd_log),
        ("numbers", cmd_numbers),
        ("pairs", cmd_pairs),
        ("snapshot", cmd_snapshot),
        ("diff", cmd_diff),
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
    p = add("pull", lit_pull, lit)
    p.add_argument("query_id")
    p.add_argument("--max", type=int, default=300)
    p = add("list", lit_list, lit)
    p.add_argument("--top", type=int, default=40)
    p.add_argument("--sort", choices=["rank", "year", "citations"], default="rank")
    p.add_argument("--grep")
    p.add_argument("--since", type=int)
    p = add("show", lit_show, lit)
    p.add_argument("numbers", type=int, nargs="+")
    p.add_argument("--chars", type=int, default=1200)
    p = add("add", lit_add, lit)
    p.add_argument("numbers", type=int, nargs="+")

    a = ap.parse_args()
    if a.cmd != "init":
        if not Path(a.root).is_dir():
            die(f"no folder {a.root}")
        os.chdir(a.root)
    a.fn(a)


if __name__ == "__main__":
    main()
