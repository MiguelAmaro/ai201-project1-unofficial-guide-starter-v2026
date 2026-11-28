import contextlib
from datetime import datetime
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import app
import config
import gate
import generate
import serve
import store


class InstrumentationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.log_path = root / "logs" / "runs.jsonl"
        self.enterContext(patch.object(app, "__file__", str(root / "app.py")))
        self.enterContext(patch.object(config, "CACHE_DIR", root / "cache"))
        self.enterContext(patch.object(config, "CACHE_ENABLED", True))
        self.enterContext(patch.object(config, "GEMINI_INPUT_PRICE_PER_1M", None))
        self.enterContext(patch.object(config, "GEMINI_OUTPUT_PRICE_PER_1M", None))
        self.enterContext(patch.object(generate, "_call_times", []))
        self.enterContext(patch.object(generate, "_session_calls", 0))
        self.enterContext(patch.object(generate, "_session_prompt_tokens", 0))
        self.enterContext(patch.object(generate, "_session_output_tokens", 0))
        self.enterContext(patch.object(generate, "_cache_hits", 0))

    def records(self):
        return [
            json.loads(line)
            for line in self.log_path.read_text(encoding="utf-8").splitlines()
        ]

    def test_answered_then_cached_query_append_one_record_each(self):
        result = SimpleNamespace(source="guide.md", text="Context", distance=0.2)
        response = SimpleNamespace(
            text="Grounded answer",
            usage_metadata=SimpleNamespace(prompt_token_count=12, candidates_token_count=4),
        )
        client = SimpleNamespace(
            models=SimpleNamespace(generate_content=lambda **kwargs: response)
        )
        with patch.object(store, "search", return_value=[result]), patch.object(
            generate, "_get_client", return_value=client
        ), patch.object(
            config, "GEMINI_INPUT_PRICE_PER_1M", 0.25
        ), patch.object(
            config, "GEMINI_OUTPUT_PRICE_PER_1M", 2.0
        ), contextlib.redirect_stdout(io.StringIO()):
            answer = app._ask_one("Question?", "city_guides", "v2", None, 0.5)
            first = self.log_path.read_text(encoding="utf-8")
            answer_again = app._ask_one("Question?", "city_guides", "v2", None, 0.5)

        self.assertEqual(answer, "Grounded answer")
        self.assertEqual(answer_again, answer)
        self.assertTrue(self.log_path.read_text(encoding="utf-8").startswith(first))
        records = self.records()
        self.assertEqual(len(records), 2)
        for record in records:
            self.assertEqual(record["status"], "answered")
            self.assertEqual(record["answer"], answer)
            self.assertEqual(record["corpus"], "city_guides")
            self.assertEqual(record["variant"], "v2")
            self.assertEqual(record["sources"], ["guide.md"])
            self.assertEqual(record["best_distance"], 0.2)
            self.assertEqual(record["threshold"], 0.5)
            self.assertEqual(record["model"], config.MODEL)
            self.assertIsNone(record["error_type"])
            self.assertGreaterEqual(record["duration_ms"], 0)
            self.assertIsNotNone(datetime.fromisoformat(record["timestamp_utc"]).utcoffset())
        self.assertEqual(
            [(r["cache_hit"], r["input_tokens"], r["output_tokens"]) for r in records],
            [(False, 12, 4), (True, None, None)],
        )
        self.assertEqual(records[0]["input_price_per_1m_usd"], 0.25)
        self.assertEqual(records[0]["output_price_per_1m_usd"], 2.0)
        self.assertAlmostEqual(records[0]["estimated_cost_usd"], 0.000011)
        self.assertIsNone(records[1]["input_price_per_1m_usd"])
        self.assertIsNone(records[1]["output_price_per_1m_usd"])
        self.assertIsNone(records[1]["estimated_cost_usd"])

    def test_refusal_records_retrieved_sources_and_empty_retrieval(self):
        result = SimpleNamespace(source="far.md", text="Context", distance=0.9)
        with patch.object(store, "search", side_effect=[[result], []]):
            first, _ = app.instrumented_ask("Far?", threshold=0.5)
            second, _ = app.instrumented_ask("Nothing?", threshold=0.5)
        self.assertEqual(first["answer"], gate.REFUSAL)
        self.assertEqual(first["sources"], [])
        self.assertTrue(second["refused"])
        records = self.records()
        self.assertEqual(len(records), 2)
        self.assertEqual([r["status"] for r in records], ["refused", "refused"])
        self.assertEqual(records[0]["sources"], ["far.md"])
        self.assertEqual(records[0]["best_distance"], 0.9)
        self.assertEqual(records[1]["sources"], [])
        self.assertIsNone(records[1]["best_distance"])
        self.assertIsNone(records[0]["cache_hit"])
        self.assertIsNone(records[0]["input_tokens"])

    def test_exception_is_logged_once_and_propagates(self):
        result = SimpleNamespace(source="guide.md", text="Context", distance=0.2)
        with patch.object(store, "search", return_value=[result]), patch.object(
            generate, "_get_client", side_effect=ValueError("private details")
        ):
            with self.assertRaisesRegex(ValueError, "private details"):
                app.instrumented_ask("Question?", threshold=0.5)
        records = self.records()
        self.assertEqual(len(records), 1)
        record = records[0]
        self.assertEqual(record["status"], "error")
        self.assertEqual(record["error_type"], "ValueError")
        self.assertIsNone(record["answer"])
        self.assertEqual(record["sources"], ["guide.md"])
        self.assertEqual(record["best_distance"], 0.2)
        self.assertGreaterEqual(record["duration_ms"], 0)
        self.assertNotIn("private details", self.log_path.read_text(encoding="utf-8"))

    def test_ask_one_logs_and_propagates_pipeline_exception(self):
        question = "What happens when the pipeline fails?"
        with patch.object(
            app, "ask_pipeline", side_effect=RuntimeError("simulated pipeline failure")
        ) as pipeline:
            with self.assertRaisesRegex(RuntimeError, "^simulated pipeline failure$"):
                app._ask_one(question, "city_guides", "default", None, None)

        pipeline.assert_called_once()
        records = self.records()
        self.assertEqual(len(records), 1)
        record = records[0]
        self.assertEqual(record["status"], "error")
        self.assertEqual(record["error_type"], "RuntimeError")
        self.assertEqual(record["question"], question)
        self.assertEqual(record["model"], config.MODEL)
        self.assertIsNone(record["estimated_cost_usd"])
        self.assertIn(type(record["duration_ms"]), (int, float))
        self.assertGreaterEqual(record["duration_ms"], 0)
        self.assertIsNone(record["answer"])

    def test_missing_token_metadata_is_unknown(self):
        result = SimpleNamespace(source="guide.md", text="Context", distance=0.2)
        response = SimpleNamespace(
            text="Answer", usage_metadata=SimpleNamespace(prompt_token_count=7)
        )
        client = SimpleNamespace(
            models=SimpleNamespace(generate_content=lambda **kwargs: response)
        )
        with patch.object(store, "search", return_value=[result]), patch.object(
            generate, "_get_client", return_value=client
        ), patch.object(
            config, "GEMINI_INPUT_PRICE_PER_1M", 0.25
        ), patch.object(
            config, "GEMINI_OUTPUT_PRICE_PER_1M", 2.0
        ):
            app.instrumented_ask("Question?")
        record = self.records()[0]
        self.assertEqual(record["input_tokens"], 7)
        self.assertIsNone(record["output_tokens"])
        self.assertIsNone(record["estimated_cost_usd"])
        self.assertFalse(record["cache_hit"])

    def test_missing_prices_leave_cost_unknown(self):
        def fake_pipeline(*args, **kwargs):
            generate.query_measurements.get().update(input_tokens=12, output_tokens=4)
            return {"answer": "Answer", "refused": False}

        with patch.object(app, "ask_pipeline", side_effect=fake_pipeline):
            for input_price, output_price in ((None, None), (0.25, None), (None, 2.0)):
                with patch.object(
                    config, "GEMINI_INPUT_PRICE_PER_1M", input_price
                ), patch.object(
                    config, "GEMINI_OUTPUT_PRICE_PER_1M", output_price
                ):
                    app.instrumented_ask("Question?")

        records = self.records()
        self.assertEqual(len(records), 3)
        for record in records:
            self.assertIsNone(record["estimated_cost_usd"])
        self.assertEqual(records[1]["input_price_per_1m_usd"], 0.25)
        self.assertEqual(records[2]["output_price_per_1m_usd"], 2.0)

    def test_missing_token_counts_leave_cost_unknown(self):
        counts = iter(((None, 4), (12, None), (None, None), (0, 0)))

        def fake_pipeline(*args, **kwargs):
            input_tokens, output_tokens = next(counts)
            generate.query_measurements.get().update(
                input_tokens=input_tokens, output_tokens=output_tokens
            )
            return {"answer": "Answer", "refused": False}

        with patch.object(app, "ask_pipeline", side_effect=fake_pipeline), patch.object(
            config, "GEMINI_INPUT_PRICE_PER_1M", 0.25
        ), patch.object(config, "GEMINI_OUTPUT_PRICE_PER_1M", 2.0):
            for _ in range(4):
                app.instrumented_ask("Question?")

        records = self.records()
        self.assertEqual(len(records), 4)
        self.assertEqual([r["estimated_cost_usd"] for r in records], [None, None, None, 0.0])

    def test_error_record_uses_available_token_measurements(self):
        def fake_pipeline(*args, **kwargs):
            generate.query_measurements.get().update(input_tokens=12, output_tokens=4)
            raise RuntimeError("failure after token measurement")

        with patch.object(app, "ask_pipeline", side_effect=fake_pipeline), patch.object(
            config, "GEMINI_INPUT_PRICE_PER_1M", 0.25
        ), patch.object(config, "GEMINI_OUTPUT_PRICE_PER_1M", 2.0):
            with self.assertRaises(RuntimeError):
                app.instrumented_ask("Question?")

        record = self.records()[0]
        self.assertEqual(record["status"], "error")
        self.assertEqual(record["model"], config.MODEL)
        self.assertAlmostEqual(record["estimated_cost_usd"], 0.000011)

    def test_optional_price_parses_and_warns_on_invalid_values(self):
        name = "GEMINI_INPUT_PRICE_PER_1M"
        for value, expected in (("", None), ("0", 0.0), ("1.25", 1.25)):
            with self.subTest(value=value), patch.dict(config.os.environ, {name: value}):
                self.assertEqual(config._optional_price(name), expected)
        for value in ("invalid", "-1", "inf", "nan"):
            with self.subTest(value=value), patch.dict(config.os.environ, {name: value}):
                with self.assertWarnsRegex(UserWarning, name):
                    self.assertIsNone(config._optional_price(name))

    def test_timer_stops_before_log_writing(self):
        append_run = app._append_run
        with patch.object(store, "search", return_value=[]), patch.object(
            app.time, "perf_counter", side_effect=[10.0, 10.125]
        ) as clock:
            def append_after_timing(record):
                self.assertEqual(clock.call_count, 2)
                append_run(record)

            with patch.object(app, "_append_run", side_effect=append_after_timing):
                _, duration_ms = app.instrumented_ask("Question?")

        self.assertEqual(duration_ms, 125.0)
        self.assertEqual(self.records()[0]["duration_ms"], 125.0)

    def test_web_request_logs_once_and_invalid_request_does_not_log(self):
        result = SimpleNamespace(source="far.md", text="Context", distance=0.9)
        client = serve.app.test_client()
        with patch.object(store, "search", return_value=[result]):
            invalid = client.post("/ask", json={})
            self.assertEqual(invalid.status_code, 400)
            self.assertFalse(self.log_path.exists())
            response = client.post("/ask", json={"question": "Far?"})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json()["refused"])
        self.assertEqual(len(self.records()), 1)

    def test_web_pipeline_error_is_logged_once(self):
        with patch.object(store, "search", side_effect=ValueError("failure")):
            response = serve.app.test_client().post("/ask", json={"question": "Q?"})
        self.assertEqual(response.status_code, 500)
        records = self.records()
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["status"], "error")
        self.assertEqual(records[0]["error_type"], "ValueError")
        self.assertIsNone(records[0]["best_distance"])

    def test_logging_failure_does_not_mask_pipeline_exception(self):
        with patch.object(store, "search", side_effect=ValueError("original")), patch.object(
            app, "_append_run", side_effect=OSError("disk")
        ), contextlib.redirect_stderr(io.StringIO()) as stderr:
            with self.assertRaisesRegex(ValueError, "original"):
                app.instrumented_ask("Question?")
        self.assertIn("Audit log write failed: OSError", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
