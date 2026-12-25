#!/usr/bin/env python3
"""Offline unit and end-to-end tests for lit_engine.py and rp.py (stdlib unittest only)."""

from __future__ import annotations

import contextlib
import io
import json
import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / ".claude" / "skills" / "research-paper" / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import lit_engine  # noqa: E402
import rp  # noqa: E402


def make_png(width: int, height: int) -> bytes:
    """Create minimal valid PNG header bytes for dimension checks."""
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + struct.pack(">II", width, height) + b"\x08\x02\x00\x00\x00"


@contextlib.contextmanager
def chdir(path: Path):
    old = Path.cwd()
    os.chdir(path)
    try:
        yield
    finally:
        os.chdir(old)


class TestLitEngineNormalizationAndParsers(unittest.TestCase):
    def test_normalization_helpers(self) -> None:
        self.assertEqual(lit_engine.normalize_doi("https://doi.org/10.1000/XYZ.123)."), "10.1000/xyz.123")
        self.assertEqual(lit_engine.normalize_doi("doi: 10.1038/s41586-026-10265-5"), "10.1038/s41586-026-10265-5")
        self.assertEqual(lit_engine.strip_arxiv_version("https://arxiv.org/abs/2401.12345v3"), "2401.12345")
        self.assertEqual(lit_engine.strip_arxiv_version("arXiv:2401.12345v1.pdf"), "2401.12345")
        self.assertEqual(lit_engine.normalize_title("Retrieval-Augmented: A Survey!"), "retrieval augmented a survey")
        self.assertEqual(
            lit_engine.strip_jats_html("<jats:title>Abstract</jats:title><jats:p>Hello &amp; world.</jats:p>"),
            "Hello & world.",
        )
        self.assertEqual(
            lit_engine.rebuild_inverted_index_abstract({"world": [1], "Hello": [0]}),
            "Hello world",
        )
        self.assertEqual(lit_engine.extract_first_author_surname(["Smith, Jane"]), "smith")
        self.assertEqual(lit_engine.extract_first_author_surname(["John Q. Doe Jr."]), "doe")

    def test_parse_arxiv_xml(self) -> None:
        xml = b"""<?xml version="1.0" encoding="UTF-8"?>
        <feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">
          <entry>
            <id>http://arxiv.org/abs/2405.00001v2</id>
            <published>2024-05-01T12:00:00Z</published>
            <title>  Sparse Attention  for Long Context </title>
            <summary>We evaluate sparse attention across benchmarks.</summary>
            <author><name>Alice Nguyen</name></author>
            <author><name>Bob Tran</name></author>
            <arxiv:doi>10.48550/arXiv.2405.00001</arxiv:doi>
            <arxiv:journal_ref>NeurIPS 2024</arxiv:journal_ref>
          </entry>
        </feed>"""
        rows = lit_engine.parse_arxiv_xml(xml)
        self.assertEqual(len(rows), 1)
        p = rows[0]
        self.assertEqual(p["arxiv_id"], "2405.00001")
        self.assertEqual(p["first_published"], "2024-05-01")
        self.assertEqual(p["title"], "Sparse Attention for Long Context")
        self.assertEqual(p["authors"], ["Alice Nguyen", "Bob Tran"])
        self.assertEqual(p["venue"], "NeurIPS 2024")
        self.assertEqual(p["source"], "arxiv")

    def test_parse_openalex_json(self) -> None:
        payload = {
            "meta": {"next_cursor": "cur_2"},
            "results": [
                {
                    "id": "https://openalex.org/W123",
                    "doi": "https://doi.org/10.1000/oa1",
                    "title": "Clinical RAG Benchmark",
                    "publication_date": "2025-02-10",
                    "ids": {"arxiv": "https://arxiv.org/abs/2501.00010v1", "pmid": "https://pubmed.ncbi.nlm.nih.gov/998877"},
                    "primary_location": {"source": {"display_name": "Nature Medicine"}},
                    "authorships": [{"author": {"display_name": "Carol Lin"}}],
                    "cited_by_count": 42,
                    "abstract_inverted_index": {"Clinical": [0], "RAG": [1], "improves": [2], "recall.": [3]},
                }
            ],
        }
        rows, nxt = lit_engine.parse_openalex_json(payload)
        self.assertEqual(nxt, "cur_2")
        self.assertEqual(rows[0]["abstract"], "Clinical RAG improves recall.")
        self.assertEqual(rows[0]["doi"], "10.1000/oa1")
        self.assertEqual(rows[0]["arxiv_id"], "2501.00010")
        self.assertEqual(rows[0]["pmid"], "998877")
        self.assertEqual(rows[0]["citation_count"], 42)

    def test_parse_crossref_json(self) -> None:
        payload = {
            "message": {
                "next-cursor": "cr_next",
                "items": [
                    {
                        "DOI": "10.1000/CR1",
                        "title": ["Evaluating <i>Robust</i> Models"],
                        "abstract": "<jats:p>We test robustness under shift.</jats:p>",
                        "container-title": ["Journal of ML"],
                        "published-print": {"date-parts": [[2025, 6, 15]]},
                        "published-online": {"date-parts": [[2025, 3, 1]]},
                        "author": [{"given": "Dan", "family": "Kim"}],
                        "is-referenced-by-count": 17,
                    }
                ],
            }
        }
        rows, nxt = lit_engine.parse_crossref_json(payload)
        self.assertEqual(nxt, "cr_next")
        self.assertEqual(rows[0]["title"], "Evaluating Robust Models")
        self.assertEqual(rows[0]["abstract"], "We test robustness under shift.")
        self.assertEqual(rows[0]["first_published"], "2025-03-01")
        self.assertEqual(rows[0]["citation_count"], 17)

    def test_parse_pubmed_xml(self) -> None:
        xml = b"""<?xml version="1.0"?>
        <PubmedArticleSet>
          <PubmedArticle>
            <MedlineCitation>
              <PMID>38123456</PMID>
              <Article>
                <Journal><Title>BMJ Open</Title><JournalIssue><PubDate><Year>2024</Year><Month>Feb</Month><Day>14</Day></PubDate></JournalIssue></Journal>
                <ArticleTitle>Diagnostic AI Accuracy</ArticleTitle>
                <Abstract>
                  <AbstractText Label="METHODS">Prospective cohort of 500 patients.</AbstractText>
                  <AbstractText Label="RESULTS">Sensitivity was 91%.</AbstractText>
                </Abstract>
                <AuthorList>
                  <Author><LastName>Patel</LastName><ForeName>Riya</ForeName></Author>
                </AuthorList>
              </Article>
            </MedlineCitation>
            <PubmedData>
              <ArticleIdList>
                <ArticleId IdType="doi">10.1136/bmjopen-2024-001</ArticleId>
              </ArticleIdList>
            </PubmedData>
          </PubmedArticle>
        </PubmedArticleSet>"""
        rows = lit_engine.parse_pubmed_xml(xml)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["pmid"], "38123456")
        self.assertEqual(rows[0]["doi"], "10.1136/bmjopen-2024-001")
        self.assertIn("METHODS: Prospective cohort", rows[0]["abstract"])
        self.assertEqual(rows[0]["first_published"], "2024-02-14")

    def test_parse_s2_json(self) -> None:
        payload = {
            "token": "tok_2",
            "data": [
                {
                    "paperId": "s2abc",
                    "externalIds": {"DOI": "10.1000/s2test", "ArXiv": "2402.11111"},
                    "title": "Grounded QA",
                    "abstract": "Citation grounded answering.",
                    "authors": [{"name": "Eva Park"}],
                    "venue": "ACL",
                    "publicationDate": "2024-08-01",
                    "citationCount": 55,
                }
            ],
        }
        rows, tok = lit_engine.parse_s2_json(payload)
        self.assertEqual(tok, "tok_2")
        self.assertEqual(rows[0]["s2_id"], "s2abc")
        self.assertEqual(rows[0]["arxiv_id"], "2402.11111")
        self.assertEqual(rows[0]["citation_count"], 55)

    def test_dedup_and_merge_and_ranking(self) -> None:
        p_arxiv = {
            "title": "Causal Discovery with LLMs",
            "abstract": "A much longer detailed abstract describing causal discovery benchmarks and ablations.",
            "first_published": "2024-01-10",
            "authors": ["Jane Smith"],
            "doi": "10.1000/causal1",
            "arxiv_id": "2401.00001v1",
            "venue": "arXiv preprint",
            "citation_count": 5,
            "source": "arxiv",
            "_src_rank": 1,
        }
        p_crossref = {
            "title": "Causal Discovery with LLMs",
            "abstract": "Short abstract.",
            "first_published": "2024-09-01",
            "authors": ["Jane Smith", "Tom Lee"],
            "doi": "https://doi.org/10.1000/CAUSAL1",
            "venue": "ICML 2024",
            "citation_count": 30,
            "source": "crossref",
            "_src_rank": 2,
        }
        p_fuzzy = {
            "title": "Causal Discovery with LLMs!",
            "abstract": None,
            "first_published": "2025-01-01",
            "authors": ["Smith, Jane"],
            "doi": None,
            "venue": "OpenAlex mirror",
            "citation_count": 35,
            "source": "openalex",
            "_src_rank": 3,
        }
        p_other = {
            "title": "Unrelated Quantum Optics Study",
            "abstract": "Photons in optical cavities.",
            "first_published": "2024-05-01",
            "authors": ["Jane Smith"],
            "doi": "10.1000/quantum",
            "venue": "Phys Rev",
            "citation_count": 100,
            "source": "crossref",
            "_src_rank": 1,
        }
        merged = lit_engine.dedup_and_merge([p_arxiv, p_crossref, p_fuzzy, p_other])
        self.assertEqual(len(merged), 2)
        ranked = lit_engine.rank_papers(merged, "causal discovery llm")
        self.assertEqual(ranked[0]["doi"], "10.1000/causal1")
        self.assertEqual(ranked[0]["first_published"], "2024-01-10")  # earliest from arXiv
        self.assertEqual(ranked[0]["venue"], "ICML 2024")  # authoritative from Crossref
        self.assertEqual(ranked[0]["citation_count"], 35)  # max across sources
        self.assertEqual(ranked[0]["arxiv_id"], "2401.00001")
        self.assertEqual(ranked[0]["authors"], ["Jane Smith", "Tom Lee"])
        self.assertIn("arxiv", ranked[0]["source"])
        self.assertIn("crossref", ranked[0]["source"])
        self.assertIn("openalex", ranked[0]["source"])

    def test_bibtex_and_ris_importers(self) -> None:
        bib = """
        @article{smith2024,
          title = {Benchmarking {LLM} Grounding},
          author = {Smith, Jane and Nguyen, Minh},
          journal = {TACL},
          year = {2024},
          doi = {10.1162/tacl_a_001},
          abstract = {We benchmark citation grounding.}
        }
        """
        bib_rows = lit_engine.parse_bibtex(bib)
        self.assertEqual(len(bib_rows), 1)
        self.assertEqual(bib_rows[0]["title"], "Benchmarking LLM Grounding")
        self.assertEqual(bib_rows[0]["authors"], ["Jane Smith", "Minh Nguyen"])
        self.assertEqual(bib_rows[0]["doi"], "10.1162/tacl_a_001")

        ris = "\n".join([
            "TY  - JOUR",
            "TI  - Clinical Screening with Dual Reviewers",
            "AU  - Tran, Hoa",
            "AU  - Lee, Jin",
            "PY  - 2025/04/01",
            "JF  - Lancet Digital Health",
            "DO  - 10.1016/S2589-7500(25)00010-1",
            "AB  - Dual blinded screening improved recall.",
            "ER  - ",
        ])
        ris_rows = lit_engine.parse_ris(ris)
        self.assertEqual(len(ris_rows), 1)
        self.assertEqual(ris_rows[0]["authors"], ["Hoa Tran", "Jin Lee"])
        self.assertEqual(ris_rows[0]["first_published"], "2025-01-01")
        self.assertEqual(ris_rows[0]["venue"], "Lancet Digital Health")

    def test_direct_search_partial_failure_resilience(self) -> None:
        class FakeFetcher(lit_engine.RateLimitedFetcher):
            def get(self, source: str, url: str, headers=None, timeout: float = 30.0) -> bytes:
                if source == "semantic_scholar":
                    raise RuntimeError("HTTP 429 rate limited")
                if source == "openalex":
                    return json.dumps({
                        "meta": {},
                        "results": [{"id": "https://openalex.org/W1", "doi": "10.1000/a1", "title": "Graph RAG", "publication_year": 2025}],
                    }).encode()
                return b"{}"

        papers, counts, failed = lit_engine.direct_search(
            "graph rag",
            max_papers=10,
            sources=("openalex", "semantic_scholar"),
            fetcher_obj=FakeFetcher(),
        )
        self.assertEqual(len(papers), 1)
        self.assertEqual(counts["openalex"], 1)
        self.assertIn("semantic_scholar", failed)


class TestRpScientificChecksAndLifecycle(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name) / "paper1"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _run_cli(self, *args: str) -> str:
        buf = io.StringIO()
        with mock.patch.object(sys, "argv", ["rp.py", *args]), contextlib.redirect_stdout(buf):
            rp.main()
        return buf.getvalue()

    def test_pre_registration_and_numbers(self) -> None:
        self._run_cli("init", str(self.root), "--title", "Test Study")
        with chdir(self.root):
            Path("method.md").write_text(
                "# Method\n\n## Planned keys\n- `acc_ours`: main accuracy\n- `acc_null_ablation`: ablation result\n",
                encoding="utf-8",
            )
            Path("results/main.csv").write_text("metric,val\nacc_ours,0.873\nacc_null,0.501\n", encoding="utf-8")
            Path("results/values.json").write_text(
                json.dumps({"acc_ours": {"value": 87.3, "text": "87.3%", "source": "results/main.csv"}}),
                encoding="utf-8",
            )
            issues = rp.check_numbers(draft=False)
            self.assertTrue(any(lv == "ERROR" and "acc_null_ablation" in msg for lv, msg in issues))

            # Adding the planned null result clears the error
            Path("results/values.json").write_text(
                json.dumps({
                    "acc_ours": {"value": 87.3, "text": "87.3%", "source": "results/main.csv"},
                    "acc_null_ablation": {"value": 50.1, "text": "50.1%", "source": "results/main.csv"},
                }),
                encoding="utf-8",
            )
            issues = rp.check_numbers(draft=False)
            self.assertEqual([i for i in issues if i[0] == "ERROR"], [])

            # Hand-typed numbers & [MISSING] detection in draft.md
            Path("draft.md").write_text(
                "# Results\n\nAccuracy reached {{acc_ours}} in 2025 (Table 1). We also got 92.5% manually.\n[MISSING: p-value]\n",
                encoding="utf-8",
            )
            draft_issues = rp.check_numbers(draft=True)
            self.assertTrue(any(lv == "ERROR" and "[MISSING" in msg for lv, msg in draft_issues))
            self.assertTrue(any(lv == "WARN" and "92.5%" in msg for lv, msg in draft_issues))

    def test_citations_locator_abstract_overclaim_and_online_fallbacks(self) -> None:
        self._run_cli("init", str(self.root), "--title", "Citation Test")
        with chdir(self.root):
            refs = [
                {"id": "smith2024", "title": "Fulltext Paper", "DOI": "10.1000/good"},
                {"id": "lee2025", "title": "Abstract Only Study"},
            ]
            Path("refs.json").write_text(json.dumps(refs), encoding="utf-8")
            Path("notes.md").write_text(
                "## smith2024\nread: fulltext\nFinding: something without locator.\n\n"
                "## lee2025\nread: abstract\nFinding: general topic.\n",
                encoding="utf-8",
            )
            Path("draft.md").write_text(
                "Prior work established the baseline [@smith2024]. "
                "Another study reported 84.2% accuracy with sample size n = 200 [@lee2025].\n",
                encoding="utf-8",
            )
            issues = rp.check_citations(online=False)
            self.assertTrue(any("no locator" in msg for _, msg in issues))
            self.assertTrue(any("abstract-only but cited with specific metrics" in msg for _, msg in issues))

            # Mock online lookup: smith2024 resolves cleanly; lee2025 misses Crossref and hits OpenAlex fallback
            def fake_http(url: str, data=None, accept="application/json", timeout=30):
                if "doi.org/10.1000/good" in url:
                    return {"title": "Fulltext Paper", "author": [{"family": "Smith", "given": "J."}]}
                if "api.crossref.org/works/10.1000" in url:
                    return {"message": {"updated-by": []}}
                if "api.crossref.org/works?query.bibliographic" in url:
                    return {"message": {"items": []}}
                raise AssertionError(f"unexpected URL {url}")

            with (
                mock.patch.object(rp, "http", side_effect=fake_http),
                mock.patch.object(
                    lit_engine,
                    "lookup_openalex_by_title",
                    return_value={"title": "Abstract Only Study", "doi": "10.1000/oa_found"},
                ),
            ):
                online_issues = rp.check_citations(online=True)
            self.assertTrue(any("matched on OpenAlex (10.1000/oa_found)" in msg for lv, msg in online_issues if lv == "WARN"))
            self.assertEqual([i for i in online_issues if i[0] == "ERROR"], [])

    def test_diff_claim_strength_linter(self) -> None:
        old = [
            "Our observational findings suggest that X may be associated with Y.",
            "The ablation yielded {{acc_null}} with no gain.",
        ]
        new = [
            "Our observational findings prove that X causes Y and is the first study to do so.",
            "The ablation was omitted for brevity.",
        ]
        issues = rp.audit_diff_lines(old, new)
        msgs = "\n".join(m for _, m in issues)
        self.assertIn("prove", msgs)
        self.assertIn("causes", msgs)
        self.assertIn("first study to", msgs)
        self.assertIn("lost hedge", msgs)
        self.assertIn("{{acc_null}}", msgs)

    def test_7_mode_audit_and_figures_checks(self) -> None:
        self._run_cli("init", str(self.root), "--title", "Audit Test")
        with chdir(self.root):
            # Missing audit.md fails when required
            self.assertTrue(any(lv == "ERROR" for lv, _ in rp.check_audit(required=True)))
            self.assertEqual([i for i in rp.check_audit(required=False) if i[0] == "ERROR"], [])

            # SUSPECTED and missing reasoning on OVERRIDDEN fail
            Path("audit.md").write_text(
                "| Mode | Failure | Status | Evidence |\n"
                "|---|---|---|---|\n"
                "| M1 | Bug | CLEAR | script ok |\n"
                "| M2 | Citation | CLEAR | verified |\n"
                "| M3 | Result | CLEAR | csv match |\n"
                "| M4 | Shortcut | SUSPECTED | need ablation |\n"
                "| M5 | Reframed | OVERRIDDEN | ok |\n"
                "| M6 | Method | CLEAR | matches |\n"
                "| M7 | Frame | CLEAR | confirmed |\n",
                encoding="utf-8",
            )
            audit_issues = rp.check_audit(required=True)
            self.assertTrue(any("M4 is SUSPECTED" in m for lv, m in audit_issues if lv == "ERROR"))
            self.assertTrue(any("M5 is OVERRIDDEN" in m for lv, m in audit_issues if lv == "ERROR"))

            # Figures check: tiny raster warns, missing errors
            Path("figures/small.png").write_bytes(make_png(200, 150))
            Path("figures/good.png").write_bytes(make_png(1200, 800))
            Path("draft.md").write_text(
                "![Small](figures/small.png)\n![Good](figures/good.png)\n![Missing](figures/none.png)\n",
                encoding="utf-8",
            )
            fig_issues = rp.check_figures()
            self.assertTrue(any(lv == "ERROR" and "figures/none.png" in m for lv, m in fig_issues))
            self.assertTrue(any(lv == "WARN" and "200x150px" in m for lv, m in fig_issues))

    def test_full_7_stage_lifecycle_and_drift_lock(self) -> None:
        self._run_cli("init", str(self.root), "--title", "End-to-End Paper")
        with chdir(self.root):
            # Stage 1: import BibTeX + write brief/core/notes
            bib_path = self.root / "zotero.bib"
            bib_path.write_text(
                "@article{doe2024, title={Baseline Method}, author={Doe, Alex}, journal={JMLR}, year={2024}, doi={10.1000/base}}\n",
                encoding="utf-8",
            )
            self._run_cli("-C", str(self.root), "lit", "import", str(bib_path), "--add-refs")
            Path("brief.md").write_text("Question: Does X improve Y?\nchecklist: ml-empirical\n", encoding="utf-8")
            Path("core.md").write_text("Imported zotero.bib (1 paper).\n", encoding="utf-8")
            Path("notes.md").write_text("## doe2024\nread: fulltext\nloc: p. 4, Table 1\nFinding: baseline.\n", encoding="utf-8")
            self._run_cli("-C", str(self.root), "approve", "1", "--note", "Approved RQ")

            # Stage 2: method with planned key + data report
            Path("method.md").write_text("# Method\n## Planned keys\n- `f1_ours`: macro F1\n", encoding="utf-8")
            Path("data_report.md").write_text("Clean: 1000 rows.\n", encoding="utf-8")
            Path("data/clean/train.csv").write_text("x,y\n1,0\n", encoding="utf-8")
            gate2 = self._run_cli("-C", str(self.root), "approve", "2", "--note", "Approved method")
            self.assertIn("Planned keys: f1_ours", gate2)

            # Stage 3: results + figure
            Path("results/metrics.csv").write_text("model,f1\nours,0.912\n", encoding="utf-8")
            Path("results/values.json").write_text(
                json.dumps({"f1_ours": {"value": 91.2, "text": "91.2%", "source": "results/metrics.csv"}}),
                encoding="utf-8",
            )
            Path("results/summary.md").write_text("SQ1 answered by f1_ours.\n", encoding="utf-8")
            Path("figures/fig1.png").write_bytes(make_png(1200, 800))
            self._run_cli("-C", str(self.root), "approve", "3", "--note", "Approved results")

            # Stage 4: outline + draft
            Path("outline.md").write_text("# Outline\n- Methods\n- Results ({{f1_ours}})\n", encoding="utf-8")
            self._run_cli("-C", str(self.root), "approve", "4", "--note", "Approved outline")
            Path("draft.md").write_text(
                "# Methods\nFollowing prior work [@doe2024], we test X.\n\n"
                "# Results\nOur model achieved {{f1_ours}} (Figure 1).\n\n![Result](figures/fig1.png)\n",
                encoding="utf-8",
            )

            # Stage 5: snapshot, review, revise
            self._run_cli("-C", str(self.root), "snapshot")
            Path("review.md").write_text(
                "Decision: Minor\n\n"
                "| ID | Severity | Where | Problem | Fixed when | Status |\n"
                "|---|---|---|---|---|---|\n"
                "| R1 | Minor | Results | Clarify metric | Specify macro-F1 | fixed |\n",
                encoding="utf-8",
            )
            Path("draft.md").write_text(
                "# Methods\nFollowing prior work [@doe2024], we test X.\n\n"
                "# Results\nOur model achieved macro-F1 of {{f1_ours}} (Figure 1).\n\n![Result](figures/fig1.png)\n",
                encoding="utf-8",
            )
            self._run_cli("-C", str(self.root), "approve", "5", "--note", "Approved revisions")

            # Stage 6: 7-mode audit + approve 6 (mocking online DOI/Crossref)
            Path("audit.md").write_text(
                "| Mode | Failure | Status | Evidence |\n"
                "|---|---|---|---|\n"
                "| M1 | Bug | CLEAR | results/metrics.csv recomputed |\n"
                "| M2 | Citation | CLEAR | loc: in notes.md checked |\n"
                "| M3 | Result | CLEAR | {{f1_ours}} matches |\n"
                "| M4 | Shortcut | CLEAR | baseline in results/metrics.csv |\n"
                "| M5 | Reframed | CLEAR | rerun matches results/metrics.csv |\n"
                "| M6 | Method | CLEAR | matches method.md |\n"
                "| M7 | Frame | CLEAR | RQ in brief.md confirmed by author |\n"
                + "".join(f"| C{i} | item | REPORTED | Methods |\n" for i in range(1, 8)),
                encoding="utf-8",
            )
            def fake_http(url: str, data=None, accept="application/json", timeout=30):
                if "doi.org/10.1000/base" in url:
                    return {"title": "Baseline Method", "author": [{"family": "Doe", "given": "Alex"}], "issued": {"date-parts": [[2024]]}}
                return {"message": {"updated-by": []}}

            with mock.patch.object(rp, "http", side_effect=fake_http):
                self._run_cli("-C", str(self.root), "approve", "6", "--note", "Frozen")

            # Stage 7: export & verify rendered markdown
            self._run_cli("-C", str(self.root), "export", "--to", "md")
            rendered = Path("build/paper.md").read_text(encoding="utf-8")
            self.assertIn("91.2%", rendered)
            self.assertIn("(Doe, 2024)", rendered)
            self.assertIn("# References", rendered)

            # Drift lock check: editing draft.md after Gate 6 must block export
            Path("draft.md").write_text(Path("draft.md").read_text(encoding="utf-8") + "\nTampered.\n", encoding="utf-8")
            with self.assertRaises(SystemExit) as ctx:
                self._run_cli("-C", str(self.root), "export", "--to", "md")
            self.assertIn("files changed since approval", str(ctx.exception))

            # Reopen gate 6 and re-approve cleanly
            self._run_cli("-C", str(self.root), "reopen", "6", "--why", "Fix typo")
            with mock.patch.object(rp, "http", side_effect=fake_http):
                self._run_cli("-C", str(self.root), "approve", "6", "--note", "Re-frozen")
            Path("process.md").write_text("Process record complete.\n", encoding="utf-8")
            self._run_cli("-C", str(self.root), "approve", "7", "--note", "Done")
            status_out = self._run_cli("-C", str(self.root), "status")
            self.assertIn("Finished.", status_out)

    def test_auto_backend_overlap_and_retraction(self) -> None:
        self._run_cli("init", str(self.root), "--title", "Edge Case Study")
        with chdir(self.root):
            # auto backend falls back to direct when arxivLM is unreachable
            fake_paper = {
                "id": "doi:10.1000/ret1",
                "title": "Retracted Trial Study",
                "abstract": "This exact eight word sequence appears verbatim inside the abstract text.",
                "first_published": "2024-01-01",
                "authors": ["A. Author"],
                "doi": "10.1000/ret1",
                "source": "crossref",
            }
            with (
                mock.patch.object(rp, "arxivlm_reachable", return_value=False),
                mock.patch.object(lit_engine, "direct_search", return_value=([fake_paper], {"crossref": 1}, {})),
            ):
                out = self._run_cli("-C", str(self.root), "lit", "search", "trial", "--max", "5")
            self.assertIn("direct search", out)

            # Overlap catches unquoted 8-word run, ignores quoted run
            Path("draft.md").write_text(
                "This exact eight word sequence appears verbatim inside our draft [@author2024].\n\n"
                'A quoted sentence: "This exact eight word sequence appears verbatim inside" [@author2024].\n',
                encoding="utf-8",
            )
            ov = rp.check_overlap()
            warns = [m for lv, m in ov if lv == "WARN"]
            self.assertEqual(len(warns), 1)
            self.assertIn("paragraph 1", warns[0])

            # Retraction detection via Crossref updated-by
            Path("refs.json").write_text(
                json.dumps([{"id": "author2024", "title": "Retracted Trial Study", "DOI": "10.1000/ret1"}]),
                encoding="utf-8",
            )
            Path("notes.md").write_text("## author2024\nread: fulltext\nloc: p. 1\n", encoding="utf-8")

            def fake_retracted_http(url: str, data=None, accept="application/json", timeout=30):
                if "doi.org/" in url:
                    return {"title": "Retracted Trial Study"}
                return {"message": {"updated-by": [{"type": "retraction"}]}}

            with mock.patch.object(rp, "http", side_effect=fake_retracted_http):
                cit = rp.check_citations(online=True)
            self.assertTrue(any(lv == "ERROR" and "retraction notice" in m for lv, m in cit))

    def test_regression_fixes_paths_planned_keys_wording_arxiv_jpeg(self) -> None:
        # 1. Relative file path passed from caller cwd with -C <paper>
        self._run_cli("init", str(self.root), "--title", "Regression Study")
        caller_dir = self.root.parent
        rel_bib = caller_dir / "caller_export.bib"
        rel_bib.write_text(
            "@article{ng2025, title={Caller Path Test}, author={Ng, Bo}, year={2025}, doi={10.1000/caller}}\n",
            encoding="utf-8",
        )
        with chdir(caller_dir):
            out = self._run_cli("-C", str(self.root), "lit", "import", "caller_export.bib")
            self.assertIn("1 new", out)

        # 2. planned_keys reads one key per line; every other line errors, so no key is dropped silently
        with chdir(self.root):
            head = "## Planned keys\n- `ok`: valid\n"
            Path("method.md").write_text(
                head + "- `acc:test`: computed with `sklearn`\n  on `split_v2`\n\n### Secondary\n  - `f1`: nested\n* `auc`\n",
                encoding="utf-8",
            )
            self.assertEqual(rp.planned_keys(), ["ok", "acc:test", "f1", "auc"])
            self.assertEqual(rp.check_plan(), [])
            for line in (
                "- `acc`, `f1`: main metrics",
                "- `acc` (main), `f1` (secondary)",
                "- `acc` vs `f1`",
                "- `acc`: main; `f1`: second",
                "- `acc`: main;\n  `f1`: second",
                "- **`acc`**: main",
                "- Primary: `acc`",
                "- acc: no backticks",
                "  - acc: nested, no backticks",
                "1. `acc`: numbered",
                "| `acc` | main |",
                "`acc`, `f1`",
            ):
                with self.subTest(line):
                    Path("method.md").write_text(head + line + "\n", encoding="utf-8")
                    self.assertTrue(any(lv == "ERROR" and "one key per line" in m for lv, m in rp.check_plan()))

            # 3. Noun 'cause(s)' and month 'May' do not false-alarm, while 'This/that causes' IS caught
            Path("draft.md").write_text(
                "Heart disease is a leading cause of death; we analyzed all-cause mortality and root cause factors.\n"
                "We also reviewed known causes of diabetes. This cause remains unclear.\n",
                encoding="utf-8",
            )
            self.assertEqual(rp.check_claims(), [])
            Path("draft.md").write_text(
                "This causes lower mortality.\nA drug that causes harm.\n"
                "Smoking caused cancer.\nIt both causes and prevents harm.\n",
                encoding="utf-8",
            )
            claim_warns = rp.check_claims()
            self.assertEqual(len(claim_warns), 4)
            self.assertTrue(all("cause" in m for _, m in claim_warns))
            self.assertEqual(
                rp.audit_diff_lines(["Data were collected in May 2024."], ["Data were collected in June 2024."]),
                [],
            )

            # 4. JPEG dimensions with repeated 0xFF padding bytes before SOF0
            jpg = b"\xff\xd8\xff\xe0\x00\x04\x00\x00\xff\xff\xc0\x00\x0b\x08" + struct.pack(">HH", 600, 800) + b"\x03\x00\x00"
            p_jpg = Path("figures/plot.jpg")
            p_jpg.write_bytes(jpg)
            self.assertEqual(rp._image_dimensions(p_jpg), (800, 600))

        # 5. search_arxiv preserves fielded queries without prefixing all:
        seen_urls: list[str] = []

        def fake_fetcher(url: str, headers, timeout: float) -> bytes:
            seen_urls.append(url)
            return b'<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"></feed>'

        lit_engine.search_arxiv("ti:RAG AND cat:cs.CL", 5, None, None, fake_fetcher)
        self.assertEqual(len(seen_urls), 1)
        self.assertIn("ti%3ARAG", seen_urls[0])
        self.assertNotIn("all%3Ati", seen_urls[0])


if __name__ == "__main__":
    unittest.main()
