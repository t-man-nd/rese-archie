#!/usr/bin/env python3
"""Seed one known error at a time into a clean paper and require `rp.py check` to report it (offline)."""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from collections.abc import Callable
from pathlib import Path
from unittest import mock

SKILL = Path(__file__).resolve().parents[1] / ".claude" / "skills" / "research-paper"
sys.path.insert(0, str(SKILL / "scripts"))

import lit_engine  # noqa: E402
import rp  # noqa: E402

DRAFT = (
    "# Results\n\nThe model may be associated with better accuracy ({{acc}}); the ablation gave {{null_t}}.\n\n"
    "Prior work reported gains [@smith2020, p. 6].\n"
)
AT = {"row": {"model": "ours"}, "col": "acc"}
VALUES = {
    "acc": {"value": 87.3, "text": "87.3%", "source": "results/main.csv", "at": AT},
    "null_t": {"value": 0.001, "text": "0.001", "source": "results/main.csv", "at": {"row": 1, "col": "gain"}},
}
AUDIT = "".join(f"| M{i} | mode | CLEAR | checked results/main.csv |\n" for i in range(1, 8))


def write(path: str, text: str) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(text, encoding="utf-8")


def add(text: str) -> Callable[[], None]:
    return lambda: write("draft.md", DRAFT + "\n" + text + "\n")


def value(key: str, **change: object) -> Callable[[], None]:
    return lambda: write("results/values.json", json.dumps({**VALUES, key: {**VALUES[key], **change}}))


def revise(old: str, new: str) -> Callable[[], None]:
    def seed() -> None:
        assert old in DRAFT
        write("build/draft.r1.md", DRAFT)
        write("draft.md", DRAFT.replace(old, new))

    return seed


# name: (seed the error, expected level, text expected in the message)
CASES: dict[str, tuple[Callable[[], None], str, str]] = {
    "01 unknown citation": (add("Known fact [@ghost1999]."), "ERROR", "ghost1999"),
    "02 unknown citation with locator": (add("Known fact [@ghost1999, p. 6]."), "ERROR", "ghost1999"),
    "03 citation without brackets": (add("As @ghost1999 showed, it works."), "ERROR", "ghost1999"),
    "04 hand-typed number": (add("Accuracy was 91.2 percent."), "WARN", "typed by hand: 91.2"),
    "05 value not in source": (value("acc", value=99.9, text="99.9%"), "ERROR", "99.9"),
    "06 value from the wrong cell": (value("acc", value=91.2, text="91.2%"), "ERROR", "holds 0.873"),
    "07 planned key missing from values": (
        lambda: write("results/values.json", json.dumps({"acc": VALUES["acc"]})), "ERROR", "'null_t'"),
    "08 planned null result not in draft": (
        lambda: write("draft.md", DRAFT.replace("; the ablation gave {{null_t}}", "")), "ERROR", "never reported"),
    "09 no pre-registration": (lambda: write("method.md", "Design only\n"), "ERROR", "Planned keys"),
    "10 abstract-only source for a metric": (
        add("They had a sample size of many [@abs2021]."), "WARN", "abstract-only but cited"),
    "11 causal overclaim in first draft": (add("Our module causes better outcomes."), "WARN", "strong wording"),
    "12 placeholder locator": (
        lambda: write("notes.md", "## smith2020\nread: fulltext\nloc: TODO\n"), "WARN", "no locator"),
    "13 revision escalates a claim": (revise("may be associated with", "causes"), "WARN", "escalation"),
    "14 revision drops a hedge": (revise("may be associated with better", "improves"), "WARN", "lost hedge"),
    "15 revision drops a value": (revise(" ({{acc}})", ""), "WARN", "removed value placeholder {{acc}}"),
    "16 missing figure": (add("![f](figures/no.png)"), "ERROR", "figures/no.png"),
    "17 checklist declared, not answered": (
        lambda: write("brief.md", "checklist: ml-empirical\n"), "ERROR", "checklist ml-empirical"),
}


class SeededErrors(unittest.TestCase):
    def setUp(self) -> None:
        self.old = SKILL  # a folder that always exists; other tests may leave a deleted cwd
        self.root = Path(tempfile.mkdtemp())
        os.chdir(self.root)
        self.clean_paper()

    def tearDown(self) -> None:
        os.chdir(self.old)
        shutil.rmtree(self.root)

    def clean_paper(self) -> None:
        for p in self.root.iterdir():
            shutil.rmtree(p) if p.is_dir() else p.unlink()
        write("brief.md", "checklist: none\n")
        write("draft.md", DRAFT)
        write("refs.json", json.dumps([{"id": "smith2020", "title": "A"}, {"id": "abs2021", "title": "B"}]))
        write("notes.md", "## smith2020\nread: fulltext\nloc: p. 6\n\n## abs2021\nread: abstract\n")
        write("method.md", "## Planned keys\n- `acc`: accuracy\n- `null_t`: ablation\n")
        write("results/main.csv", "model,acc,gain\nours,0.873,0.001\nbase,0.912,3\n")
        write("results/values.json", json.dumps(VALUES))
        write("review.md", "Decision: Accept\n")
        write("audit.md", AUDIT)

    def issues(self) -> list[tuple[str, str]]:
        return [i for i in rp.run_checks(online=False) if i[0] != "INFO" and "without --online" not in i[1]]

    def test_clean_paper_has_no_findings(self) -> None:
        self.assertEqual([i for i in self.issues() if i[0] == "ERROR"], [])
        self.assertEqual([m for lv, m in self.issues() if not m.startswith("citations: not")], [])

    def test_every_seeded_error_is_reported(self) -> None:
        self.assertEqual(len(CASES), 17)
        for name, (seed, level, expected) in CASES.items():
            with self.subTest(name):
                self.clean_paper()
                self.assertFalse([m for _, m in self.issues() if expected in m], "reported before seeding")
                seed()
                self.assertTrue([m for lv, m in self.issues() if lv == level and expected in m], self.issues())

    def test_wrong_cell_without_at_is_announced(self) -> None:
        value("acc", value=91.2, text="91.2%", at=None)()
        self.assertTrue(any("no 'at' cell" in m for _, m in self.issues()))

    def test_json_cell(self) -> None:
        write("results/m.json", '{"ours": {"acc": [0.5, 0.873]}}')
        self.assertIsNone(rp.cell_error(87.3, Path("results/m.json"), "ours.acc.1"))
        self.assertIsNotNone(rp.cell_error(87.3, Path("results/m.json"), "ours.acc.0"))
        self.assertIsNotNone(rp.cell_error(87.3, Path("results/m.json"), "ours.f1"))

    def test_audit_skeleton_and_generic_evidence_fail(self) -> None:
        write("brief.md", "checklist: ml-empirical\n")
        Path("audit.md").unlink()
        with contextlib.redirect_stdout(io.StringIO()):
            rp.cmd_audit(mock.Mock())
        self.assertEqual(len(re.findall(r"^\| [MC]\d", rp.read("audit.md"), re.M)), 14)
        self.assertGreaterEqual(sum(lv == "ERROR" for lv, _ in rp.check_audit(True)), 8)
        write("brief.md", "checklist: none\n")
        write("audit.md", AUDIT.replace("checked results/main.csv", "RP check --online 0 errors"))
        self.assertEqual(sum(lv == "ERROR" for lv, _ in rp.check_audit(True)), 7)
        write("audit.md", AUDIT.replace("| M2 | mode | CLEAR |", "| M2 | mode | N/A |"))
        self.assertTrue(any("M2: N/A" in m for _, m in rp.check_audit(True)))

    def test_no_false_alarms(self) -> None:
        write("method.md", "## Planned keys\nnone: qualitative interview study\n")
        self.assertEqual(rp.check_plan(), [])
        add("This does not prove a cause. Mail a@b.org; see `@decorator`. Shown twice [@smith2020, p. 6; @abs2021].")()
        self.assertEqual([m for lv, m in self.issues() if lv == "ERROR" or "strong" in m], [])

    def test_locator_is_rendered_and_does_not_split_sentences(self) -> None:
        self.assertIn("(A, n.d., p. 6)", rp.render_md().read_text(encoding="utf-8"))
        self.assertEqual(rp.sentences("One [@a, p. 6; @b, Fig. 2]. Two."), ["One [@a, p. 6; @b, Fig. 2].", "Two."])


class SearchOrder(unittest.TestCase):
    def test_second_query_is_not_buried(self) -> None:
        def paper(t: str) -> dict[str, object]:
            return {"title": t, "authors": ["A B"], "first_published": "2024-01-01", "doi": f"10.1/{t}", "source": "crossref"}

        old = SKILL
        with tempfile.TemporaryDirectory() as d:
            os.chdir(d)
            try:
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    rp.merge_into_library([paper(f"first{i}") for i in range(60)], ranked=True)
                    rp.merge_into_library([paper("second0"), paper("first5")], ranked=True)
                    out.truncate(0)
                    args = {"grep": None, "since": None, "sort": "rank"}
                    rp.lit_list(mock.Mock(top=3, query=None, **args))
                    rp.lit_list(mock.Mock(top=9, query=2, **args))
                top, only = out.getvalue().split("(3 of 61 matches)")
                self.assertIn("second0", top)
                self.assertIn("first5", top)  # found by both queries, so it ranks first
                self.assertIn("(2 of 2 matches)", only)
            finally:
                os.chdir(old)


class TokenBudget(unittest.TestCase):
    """Instructions are paid for in every session, so their size is a tested limit (about 4 bytes per token)."""

    def test_instruction_size(self) -> None:
        def size(p: Path) -> int:
            return len(p.read_bytes())

        core = size(SKILL / "SKILL.md")
        stages = [size(p) for p in (SKILL / "stages").glob("*.md")]
        checklists = [size(p) for p in (SKILL / "checklists").glob("*.md")]
        self.assertLessEqual(core + sum(stages), 28_000, "all guides together")
        self.assertLessEqual(core + max(stages) + max(checklists), 11_000, "largest single session")

    def test_long_warning_lists_are_cut_but_errors_are_not(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rp.report([("WARN", f"numbers: {i}") for i in range(50)] + [("ERROR", f"numbers: e{i}") for i in range(20)], cap=10)
        self.assertEqual(out.getvalue().count("ERROR"), 20)
        self.assertIn("40 more", out.getvalue())
        self.assertLess(len(out.getvalue().splitlines()), 35)


if __name__ == "__main__":
    unittest.main()
