import asyncio
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from manual_eval import benchmark_assets as assets
from manual_eval import evaluate_v2 as runner
from manual_eval.benchmark_metrics import (
    execution_error,
    paired,
    summarize,
    validate_hits,
)
from test_manual import FIXTURE_PAGES, descriptor
from test_manual_vectors import FakeEmbedder

from tuagent.manual.index import read_index, read_manuals, write_index
from tuagent.manual.parser import parse_pages
from tuagent.manual.vectors import VECTOR_FILENAME, VectorError, build_vectors, corpus


class MetricTests(unittest.TestCase):
    def test_hard_negative_denominators(self):
        def negative(execution, quality, accepted=False):
            return {
                "slice": "hard_negative",
                "execution": execution,
                "quality": quality,
                "false_hit": accepted,
                "ms": 1,
                "group_count": 0,
                "reason": None,
            }

        rows = [
            negative("completed", "review", True),
            negative("completed", "review"),
            negative("timeout", "not_applicable"),
            negative("not_run", "not_applicable"),
        ]
        self.assertIsNone(summarize(rows)["hard_negative"]["false_per_scorable"])
        rows.extend(
            [negative("completed", "pass"), negative("completed", "fail", True)]
        )
        hard = summarize(rows)["hard_negative"]
        self.assertEqual(
            (hard["attempted"], hard["completed"], hard["scorable"], hard["review"]),
            (5, 4, 2, 2),
        )
        self.assertEqual((hard["false_accept"], hard["false_accept_scorable"]), (2, 1))
        self.assertEqual(hard["false_per_attempt"], 2 / 5)
        self.assertEqual(hard["false_per_completion"], 2 / 4)
        self.assertEqual(hard["false_per_scorable"], 1 / 2)
        empty = summarize([])["hard_negative"]
        for key in ("false_per_attempt", "false_per_completion", "false_per_scorable"):
            self.assertIsNone(empty[key])

    def test_visible_budget_boundaries(self):
        protocol = runner.read_json(runner.PROTOCOL)
        chars = "字" * protocol["max_excerpt_characters"]
        words = " ".join(["word"] * protocol["max_excerpt_words"])
        validate_hits(
            [
                {"excerpt": text}
                for text in (chars, "…" + chars, chars + "…", "…" + chars + "…", words)
            ]
        )
        with self.assertRaises(ValueError):
            validate_hits([{"excerpt": "ok"}] * (protocol["visible_hits"] + 1))
        for bad in (
            "…" + chars + "x…",
            words + "\nextra",
            "…" + words + " extra…",
            chars[:140] + "…" + chars[140:],
            "……" + chars,
        ):
            with self.subTest(length=len(bad)), self.assertRaises(ValueError):
                validate_hits([{"excerpt": "ok"}, {"excerpt": bad}])


class CommandTests(unittest.TestCase):
    def test_missing_inputs_no_address_or_overwrite(self):
        with tempfile.TemporaryDirectory() as root:
            target = Path(root) / "run.json"
            cmd = [
                sys.executable,
                str(Path(runner.__file__)),
                "--arms",
                *runner.ARMS,
                "--split",
                "new",
                "--pdf",
                str(Path(root) / "missing.pdf"),
                "--index-dir",
                root,
                "--out",
                str(target),
            ]

            def invoke():
                return subprocess.run(
                    cmd,
                    env={**os.environ, "OLLAMA_BASE_URL": ""},
                    capture_output=True,
                    check=False,
                )

            self.assertEqual(invoke().returncode, 1)
            before = target.read_bytes()
            result = json.loads(before)
            self.assertEqual(result["split"], "section12")
            for arm, r in result["arms"].items():
                self.assertFalse(r["comparable"])
                self.assertEqual(r["summary"]["search"]["planned"], 7)
                self.assertEqual(r["summary"]["all"]["attempted"], 0)
                self.assertIsNone(r["summary"]["p95_ms"])
                self.assertEqual(
                    "embedding_not_configured" in r["errors"], arm in runner.VECTOR_ARMS
                )
            self.assertEqual(invoke().returncode, 2)
            self.assertEqual(target.read_bytes(), before)

    def test_degraded_or_missing_route(self):
        case = {"slice": "zh_no_code"}
        result = SimpleNamespace(is_error=False)
        payload = {"status": "ok", "requested_mode": "rrf", "actual_mode": "rrf"}
        trace = {"rules": [[]], "vector": [[]]}

        def classify(**extra):
            return execution_error("rrf", case, {**payload, **extra}, trace, result, {})

        self.assertEqual(classify(fallback_reason="embedding_timeout"), "degraded")
        self.assertEqual(classify(actual_mode="hybrid_concepts"), "degraded")
        self.assertEqual(classify(), "vector_route_missing")
        self.assertEqual(
            classify(vector_error="vector_cache_invalid"), "vector_cache_invalid"
        )
        self.assertEqual(
            classify(service_errors={"embedding": "embedding_timeout"}),
            "embedding_timeout",
        )
        self.assertEqual(classify(actual_mode=None), "route_missing")

    def test_paired_changes(self):
        def arm(qualities):
            return {
                "comparable": True,
                "cases": [
                    {"id": str(i), "repeat": 1, "quality": q}
                    for i, q in enumerate(qualities)
                ],
            }

        a = arm(["pass", "fail", "fail", "pass"])
        b = arm(["fail", "pass", "fail", "pass"])
        self.assertEqual(
            paired(a, b),
            {
                "regression": ["0"],
                "gain": ["1"],
                "both_fail": ["2"],
                "both_pass": ["3"],
            },
        )
        b["comparable"] = False
        self.assertEqual(paired(a, b), {"incomparable": ["0", "1", "2", "3"]})


class SyntheticIndexTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.index = Path(temp.name)
        self.pdf = self.index / "synthetic"
        self.pdf.write_bytes(b"asset identity fixture only")
        sha = assets.file_sha(self.pdf)
        write_index(self.index, descriptor(), sha, 10, 12, parse_pages(FIXTURE_PAGES))
        with read_index(self.index) as db:
            self.docs = corpus(db, read_manuals(db))
        self.model = FakeEmbedder()
        self.protocol = {
            "pdf_sha256": sha,
            "corpus_sha256": self.docs.sha256,
            "embedding_model": self.model.model,
            "embedding_digest": self.model.revision,
        }
        self.dataset = {
            "pdf_sha256": sha,
            "retrievable_passages": len(self.docs.ids),
            "section": "4.2",
            "scope": {
                "document_number": "TUAGENT-SYNTHETIC",
                "edition": "fixture-1",
                "language": "en",
                "device_series": "G120",
                "control_unit": "TU-CONTROL_A",
                "firmware": "test firmware",
            },
            "questions": [
                {
                    "id": "Q",
                    "slice": "zh_no_code",
                    "query": "减速时直流母线过压有哪些原因？",
                    "evidence": [
                        [["F30002", "cause", 11, "regenerates energy"]],
                        [["F30002", "cause", 12, "Line supply voltage can be high"]],
                    ],
                },
                {
                    "id": "L",
                    "slice": "lookup",
                    "tool": "lookup_drive_code",
                    "args": {"code": "F30002"},
                    "evidence": [[["F30002", "title", 10, "DC link overvoltage"]]],
                },
                {
                    "id": "S",
                    "slice": "scope",
                    "query": "overvoltage",
                    "args": {"edition": "absent"},
                    "status": "version_not_applicable",
                },
            ],
        }
        errors, self.checked = self.check_assets()
        self.assertEqual(errors, [])

    def check_assets(self):
        return assets.shared_assets(
            self.pdf, self.index, self.dataset, self.protocol, {}
        )

    def run_fixture(self, arm, model=None):
        return asyncio.run(
            runner.run_arm(
                arm,
                runner.parameters(arm, 24),
                self.index,
                self.dataset,
                self.checked,
                [],
                model,
            )
        )

    def test_pdf_corpus_alternative_and_index_rejected(self):
        self.protocol["pdf_sha256"] = "bad"
        self.assertEqual(self.check_assets()[0], ["pdf_mismatch"])
        self.protocol["pdf_sha256"] = self.dataset["pdf_sha256"]
        self.protocol["corpus_sha256"] = "bad"
        self.assertEqual(self.check_assets()[0], ["corpus_mismatch"])
        self.protocol["corpus_sha256"] = self.docs.sha256
        self.dataset["questions"][0]["evidence"][0].append(
            ["F30002", "cause", 11, "absent"]
        )
        self.assertEqual(self.check_assets()[0], ["evidence_mismatch"])
        (self.index / "manuals.sqlite3").write_bytes(b"invalid")
        self.assertEqual(self.check_assets()[0], ["index_invalid"])

    def test_overlong_excerpt_prevents_comparison(self):
        self.dataset["questions"][0]["query"] = "F30002 overvoltage cause"
        with patch("tuagent.manual.tools._excerpt", return_value="word " * 25):
            result = self.run_fixture("default")
        self.assertFalse(result["comparable"])
        self.assertEqual(result["cases"][0]["reason"], "invalid_output")
        self.assertEqual(result["summary"]["answerable"]["scorable"], 0)
        self.assertEqual(result["summary"]["answerable"]["support5"], 0)

    def test_rules_no_vector_or_service(self):
        with (
            patch.object(assets, "OllamaEmbedder", side_effect=AssertionError),
            patch.object(assets, "_load", side_effect=AssertionError),
        ):
            for arm in ("default", "rules_items"):
                r = self.run_fixture(arm)
                self.assertTrue(r["comparable"], r["errors"])
                q, lookup, s = r["cases"]
                self.assertEqual(lookup["quality"], "pass")
                self.assertEqual(s["quality"], "pass")
                self.assertEqual(len(q["groups"]), 2)
                self.assertEqual(q["requests"], {})
                self.assertNotIn("fixture motor", json.dumps(r))
                self.assertEqual(r["summary"]["p95_ms"], max(q["ms"], s["ms"]))

    def build(self):
        if not importlib.util.find_spec("numpy"):
            self.skipTest("manual-vector extra unavailable")
        build_vectors(self.index, self.model)
        cache = assets._load(self.index / VECTOR_FILENAME)
        self.protocol["matrix_sha256"] = cache.manifest["matrix_sha256"]

    def test_cache_identity_and_explicit_service(self):
        self.build()

        def check(url="https://test.invalid"):
            return assets.vector_assets(
                self.index,
                self.docs,
                self.protocol,
                url,
                self.model.model,
                runner.parameters("fusion", 24)["embedding"],
                {},
            )[0]

        with patch.object(assets, "OllamaEmbedder") as client:
            self.assertEqual(check(""), "embedding_not_configured")
            self.assertIsNone(check())
            client.assert_called_once()
            self.protocol["embedding_digest"] = "bad"
            self.assertEqual(check(), "embedding_model_mismatch")
            self.protocol["matrix_sha256"] = "bad"
            self.assertEqual(check(), "matrix_mismatch")
            self.docs.ids.reverse()
            self.assertEqual(check(), "vector_corpus_mismatch")
            path = self.index / VECTOR_FILENAME
            path.write_bytes(b"broken")
            self.assertEqual(check(), "vector_cache_invalid")
            path.unlink()
            self.assertEqual(check(), "vector_cache_missing")
            client.assert_called_once()

    def test_vector_success_and_model_drift(self):
        self.build()
        for arm in runner.VECTOR_ARMS:
            r = self.run_fixture(arm, self.model)
            self.assertTrue(r["comparable"], r["errors"])
            q, lookup, s = r["cases"]
            self.assertEqual(q["requests"], {"tags": 1, "embed": 1})
            self.assertTrue(q["candidate_hit20"]["vector"])
            self.assertEqual((lookup["requests"], s["requests"]), ({}, {}))
            self.assertEqual(r["live_digest"], self.model.revision)
        self.model.revision = "b" * 64
        r = self.run_fixture("fusion", self.model)
        self.assertEqual(r["errors"], ["embedding_model_mismatch"])
        self.assertFalse(r["comparable"])
        self.assertEqual(r["summary"]["all"]["attempted"], 0)

    def test_service_failure_during_warmup_or_search(self):
        self.build()
        with patch.object(
            self.model,
            "digest",
            side_effect=VectorError("embedding_unavailable", "hidden"),
        ):
            r = self.run_fixture("fusion", self.model)
        self.assertEqual(r["errors"], ["embedding_unavailable"])
        self.assertNotIn("hidden", json.dumps(r))
        for arm in runner.VECTOR_ARMS:
            with patch.object(
                self.model,
                "embed",
                side_effect=[[[1, 0, 0]], VectorError("embedding_timeout", "hidden")],
            ):
                r = self.run_fixture(arm, self.model)
            q, _, s = r["cases"]
            self.assertFalse(r["comparable"])
            self.assertEqual(q["execution"], "timeout")
            self.assertEqual(q["quality"], "not_applicable")
            self.assertEqual(r["summary"]["search"]["completed"], 1)
            self.assertEqual(r["summary"]["p95_ms"], max(q["ms"], s["ms"]))
            self.assertEqual(r["summary"]["search"]["pass_per_attempt"], 0.5)
            self.assertEqual(r["summary"]["search"]["pass_per_completion"], 1)

    def test_mixed_arms_isolation_and_redaction(self):
        args = SimpleNamespace(
            split="dev",
            pdf=self.pdf,
            index_dir=self.index,
            arms=list(runner.ARMS),
            embedding_threads=24,
        )
        protocol = runner.read_json(runner.PROTOCOL) | self.protocol
        read = runner.read_json

        def fixture(path):
            return protocol if path == runner.PROTOCOL else read(path)

        with (
            patch.object(runner, "read_json", side_effect=fixture),
            patch.dict(
                os.environ,
                {
                    "OLLAMA_BASE_URL": "https://secret.invalid",
                    "EMBEDDING_MODEL": "wrong",
                },
            ),
            patch.object(assets, "OllamaEmbedder", side_effect=AssertionError),
        ):
            report = asyncio.run(runner.benchmark(args, self.dataset))
        for name, r in report["arms"].items():
            if name in runner.VECTOR_ARMS:
                self.assertFalse(r["comparable"])
                self.assertEqual(r["errors"], ["embedding_model_mismatch"])
            else:
                self.assertTrue(r["comparable"])
        self.assertNotIn("secret.invalid", json.dumps(report))
        self.assertNotIn("regenerates energy", json.dumps(report))
        self.assertEqual(
            report["paired_vs_default"]["fusion"]["incomparable"], ["Q", "L", "S"]
        )
