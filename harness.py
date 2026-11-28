import contextlib
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time
from unittest.mock import patch

import requests

ROOT = Path(__file__).resolve().parent
PORT = 5000
URL = f"http://127.0.0.1:{PORT}/ask"
HEALTH_URL = f"http://127.0.0.1:{PORT}/health"
REQUEST_TIMEOUT_SECONDS = 5
LOGGING_REQUEST_TIMEOUT_SECONDS = 120
SERVER_READY_TIMEOUT_SECONDS = 30
RUN_LOG_PATH = ROOT / "logs" / "runs.jsonl"

CRITERION_1_TARGET = (
    "The HTTP `/ask` endpoint returns a valid response in under 5 seconds "
    "for 100% of test requests (or times out gracefully with an error)."
)

CRITERION_1_DATA = (
    (
        "When should I visit Pellew Sands to avoid beach crowds?",
        "Which town in the region is easiest to navigate with limited mobility?",
        "Where in Marchwood might I still need cash?",
    ),
    (
        "Which months are quieter for a beach trip to Pellew Sands?",
        "At what times do pubs in Kestrelford serve customers?",
        "Which walks in the region lead to a lighthouse, and how long does each take?",
    ),
    (
        "How can a visitor avoid crowds at Pellew Sands?",
        "Is cash useful in Marchwood, and where might I need it?",
        "What are the lighthouse walks in the region and their durations?",
    ),
)

CRITERION_2_TARGET = (
    "Every CLI question (`python app.py ask`) and every valid HTTP POST `/ask` "
    "request must produce exactly one JSONL record in `logs/runs.jsonl`, "
    "including answered, refused, and error cases. Invalid HTTP requests "
    "without a question do not run the pipeline and do not produce a record."
)

CRITERION_2_DATA = (
    (
        "Which month is best for walking at Elder Ness?",
        "Where in Marchwood can travelers use cash?",
        "How long is the coastal path at Halden Bay?",
    ),
    (
        "Which routes reach the Elder Ness lighthouse?",
        "What should visitors know about getting around Thornby Wells?",
        "Where can visitors find a bakery in Kestrelford?",
    ),
    (
        "When is Pellew Sands quieter for a visit?",
        "Which pubs in Kestrelford serve food?",
        "What travel advice is there for visitors with limited mobility?",
    ),
)

CRITERION_3_TARGET = (
    "For 100% of injected failures, the new log record has status='error' "
    "and error_type equal to the originating exception class name."
)

CRITERION_3_DATA = (
    (RuntimeError, "simulated pipeline failure"),
    (ValueError, "simulated generation failure"),
    (TimeoutError, "simulated model timeout"),
)

CRITERION_4_TARGET = (
    "Each non-cached, non-refused query (`estimated_cost_usd` including input "
    "and output tokens) must stay below $0.001 per request. For at least 10 "
    "sampled requests, the highest observed cost is under $0.001 (the actual "
    "highest measured was $0.000429)."
)

CRITERION_4_DATA = (
    (
        "When should I go to Pellew Sands for the beach without the crowds?",
        "Which town is easiest to get around in for someone with limited mobility?",
        "Is cash still useful in Marchwood, and where might I need it?",
        "What hours do Kestrelford's pubs serve customers?",
    ),
    (
        "Which town is easiest to get around in for someone with limited mobility?",
        "Is cash still useful in Marchwood, and where might I need it?",
        "What hours do Kestrelford's pubs serve customers?",
        "Which walks in the region lead to a lighthouse, and how long does each take?",
    ),
    (
        "When should I go to Pellew Sands for the beach without the crowds?",
        "Is cash still useful in Marchwood, and where might I need it?",
        "What hours do Kestrelford's pubs serve customers?",
        "Which walks in the region lead to a lighthouse, and how long does each take?",
    ),
)

CRITERION_5_TARGET = (
    "For cached requests (`cache_hit: true`), the request-cost fields "
    "(`input_tokens`, `output_tokens`, `input_price_per_1m_usd`, "
    "`output_price_per_1m_usd`, `estimated_cost_usd`) must be null "
    "because model generation is bypassed."
)

CRITERION_5_DATA = (
    "Which month is quietest for visiting Pellew Sands?",
    "Where in Marchwood can visitors still need cash?",
    "What are the opening hours of pubs in Kestrelford?",
)

CRITERION_5_COST_FIELDS = (
    "input_tokens",
    "output_tokens",
    "input_price_per_1m_usd",
    "output_price_per_1m_usd",
    "estimated_cost_usd",
)


def _ensure_port_available():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        try:
            listener.bind(("127.0.0.1", PORT))
        except OSError as exc:
            raise RuntimeError(
                f"Port {PORT} is already in use; refusing to use or stop "
                "an unrelated server."
            ) from exc


def _wait_until_ready(process, session):
    deadline = time.monotonic() + SERVER_READY_TIMEOUT_SECONDS
    last_error = "server did not become ready"

    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(
                f"Local server exited before readiness (exit code {process.returncode})."
            )
        try:
            with session.get(HEALTH_URL, timeout=0.5) as response:
                if response.status_code == 200:
                    try:
                        health = response.json()
                    except ValueError:
                        health = {}
                    if isinstance(health, dict) and health.get("status") == "ok":
                        return
                    last_error = "health endpoint returned an unexpected response"
                else:
                    last_error = (
                        f"health endpoint returned HTTP {response.status_code}"
                    )
        except requests.RequestException as exc:
            last_error = type(exc).__name__
        time.sleep(0.1)

    raise TimeoutError(
        f"Local server was not ready after {SERVER_READY_TIMEOUT_SECONDS}s: "
        f"{last_error}"
    )


def _capture_server_output(process):
    """Print server stdout in real-time."""
    print("[HARNESS] Starting server output capture...", flush=True)
    try:
        for line in iter(process.stdout.readline, ''):
            if line:
                print(f"[SERVER] {line.rstrip()}", flush=True)
    except Exception as e:
        print(f"[HARNESS] Error reading server output: {e}", flush=True)
    finally:
        try:
            process.stdout.close()
        except:
            pass
        print("[HARNESS] Server output capture ended", flush=True)


@contextlib.contextmanager
def local_server_session(env_overrides=None):
    """Start an isolated local server and yield its dedicated HTTP session."""
    _ensure_port_available()
    session = requests.Session()
    process = None
    output_thread = None

    try:
        environment = os.environ.copy()
        environment["AI201_CACHE"] = "0"
        environment.update(env_overrides or {})
        environment["PORT"] = str(PORT)
        environment["AI201_DEBUG"] = "0"
        #environment["AI201_HARNESS_TEST"] = "ORIGIN_HARNESSSCRIPT"
        process = subprocess.Popen(
            [sys.executable, "-u", str(ROOT / "serve.py")],
            cwd=str(ROOT),
            env=environment,
            stderr=subprocess.STDOUT,
            stdout=subprocess.PIPE,
            text=True,
            bufsize=1,
        )
        
        # Start capture thread to print server output in real-time
        output_thread = threading.Thread(
            target=_capture_server_output,
            args=(process,),
            daemon=False,
        )
        output_thread.start()
        print("[HARNESS] Output capture thread started", flush=True)
        
        _wait_until_ready(process, session)
        yield session
    finally:
        try:
            session.close()
        finally:
            if process is not None:
                if process.poll() is None:
                    process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    if process.poll() is None:
                        process.kill()
                    process.wait()
            
            # Ensure output thread completes before exiting
            if output_thread is not None and output_thread.is_alive():
                output_thread.join(timeout=2)


def _measure_request(session, question):
    started = time.perf_counter()
    try:
        response = session.post(
            URL,
            json={"question": question},
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        print(f"[DEBUG] Question: {question}")
        print(f"[DEBUG] HTTP status: {response.status_code}")
        print(f"[DEBUG] HTTP body: {response.text}")
    except requests.RequestException as exc:
        elapsed_ms = (time.perf_counter() - started) * 1000
        return {
            "passed": False,
            "elapsed_ms": elapsed_ms,
            "observation": f"{type(exc).__name__} ({elapsed_ms:.2f} ms)",
        }

    elapsed_ms = (time.perf_counter() - started) * 1000
    try:
        payload = response.json()
    except ValueError:
        return {
            "passed": False,
            "elapsed_ms": elapsed_ms,
            "observation": f"invalid HTTP/JSON response ({elapsed_ms:.2f} ms)",
        }

    valid_response = (
        200 <= response.status_code < 300
        and isinstance(payload, dict)
        and isinstance(payload.get("answer"), str)
    )
    error_message = payload.get("error") if isinstance(payload, dict) else None
    graceful_server_timeout = (
        response.status_code >= 400
        and isinstance(error_message, str)
        and "timeout" in error_message.lower()
    )
    within_target = elapsed_ms < REQUEST_TIMEOUT_SECONDS * 1000
    passed = within_target and (valid_response or graceful_server_timeout)
    if graceful_server_timeout:
        observation = f"server timeout error HTTP {response.status_code}, {elapsed_ms:.2f} ms"
    elif valid_response:
        observation = f"HTTP {response.status_code}, {elapsed_ms:.2f} ms"
    else:
        observation = f"invalid HTTP/JSON response ({elapsed_ms:.2f} ms)"
    return {
        "passed": passed,
        "elapsed_ms": elapsed_ms,
        "observation": observation,
    }


def evaluate_criterion_1(test_data):
    """Run three independent latency trials and return their observations."""
    runs = []
    for questions in test_data:
        try:
            with local_server_session({"AI201_CACHE": "0"}) as session:
                results = [_measure_request(session, question) for question in questions]
            passed_count = sum(result["passed"] for result in results)
            observations = "; ".join(
                result["observation"] for result in results
            )
            runs.append(
                {
                    "passed": passed_count == len(results),
                    "observation": (
                        f"{passed_count}/{len(results)} requests met target "
                        f"({observations})"
                    ),
                }
            )
        except (OSError, RuntimeError, TimeoutError) as exc:
            runs.append(
                {
                    "passed": None,
                    "observation": f"NOT EVALUATED: {type(exc).__name__}: {exc}",
                }
            )

    if any(run["passed"] is None for run in runs):
        verdict = "NOT EVALUATED"
    elif all(run["passed"] for run in runs):
        verdict = "MET"
    else:
        verdict = "MISSED"

    return {
        "criterion": "1. Endpoint latency",
        "target": CRITERION_1_TARGET,
        "runs": runs,
        "verdict": verdict,
    }


def _log_file_offset():
    try:
        return RUN_LOG_PATH.stat().st_size
    except FileNotFoundError:
        return 0


def _new_log_records(offset):
    try:
        with RUN_LOG_PATH.open("rb") as log_file:
            log_file.seek(0, os.SEEK_END)
            current_size = log_file.tell()
            if current_size < offset:
                return [], "audit log was truncated during the request"
            log_file.seek(offset)
            appended_data = log_file.read()
    except FileNotFoundError:
        if offset:
            return [], "audit log disappeared during the request"
        return [], None

    records = []
    for line in appended_data.splitlines():
        if not line.strip():
            continue
        try:
            record = json.loads(line.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            continue
        if isinstance(record, dict):
            records.append(record)
    return records, None


def _matches_request(record, question, request_started, request_finished):
    if record.get("question") != question:
        return False
    try:
        timestamp = datetime.fromisoformat(record["timestamp_utc"])
    except (KeyError, TypeError, ValueError):
        return False
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        return False
    timestamp = timestamp.astimezone(timezone.utc)
    return request_started <= timestamp <= request_finished


def _verify_logged_request(session, question):
    try:
        offset = _log_file_offset()
    except OSError as exc:
        return {
            "passed": None,
            "observation": f"cannot read audit log position: {type(exc).__name__}",
        }

    request_started = datetime.now(timezone.utc)
    request_error = None
    try:
        response = session.post(
            URL,
            json={"question": question},
            timeout=LOGGING_REQUEST_TIMEOUT_SECONDS,
        )
        response.close()
    except requests.RequestException as exc:
        request_error = type(exc).__name__
    request_finished = datetime.now(timezone.utc)

    try:
        records, log_error = _new_log_records(offset)
    except OSError as exc:
        return {
            "passed": None,
            "observation": f"cannot read new audit records: {type(exc).__name__}",
        }
    if log_error:
        return {"passed": None, "observation": log_error}

    matching = [
        record
        for record in records
        if _matches_request(record, question, request_started, request_finished)
    ]
    passed = len(matching) == 1
    observation = f"{len(matching)} matching new record(s)"
    if request_error:
        observation += f"; HTTP {request_error}"
    return {"passed": passed, "observation": observation}


def evaluate_criterion_2(test_data):
    """Run three fresh-server trials and verify one new audit record per POST."""
    runs = []
    for questions in test_data:
        try:
            with local_server_session() as session:
                results = [
                    _verify_logged_request(session, question)
                    for question in questions
                ]
            if any(result["passed"] is None for result in results):
                passed = None
            else:
                passed = all(result["passed"] for result in results)
            observations = "; ".join(
                f"{index}: {result['observation']}"
                for index, result in enumerate(results, start=1)
            )
            runs.append(
                {
                    "passed": passed,
                    "observation": (
                        f"{sum(result['passed'] is True for result in results)}"
                        f"/{len(results)} requests logged exactly once "
                        f"({observations})"
                    ),
                }
            )
        except (OSError, RuntimeError, TimeoutError) as exc:
            runs.append(
                {
                    "passed": None,
                    "observation": f"NOT EVALUATED: {type(exc).__name__}: {exc}",
                }
            )

    if any(run["passed"] is None for run in runs):
        verdict = "NOT EVALUATED"
    elif all(run["passed"] for run in runs):
        verdict = "MET"
    else:
        verdict = "MISSED"

    return {
        "criterion": "2. Audit log completeness",
        "target": CRITERION_2_TARGET,
        "runs": runs,
        "verdict": verdict,
    }


def evaluate_criterion_3(test_data):
    """Inject pipeline exceptions and verify their isolated audit records."""
    import app

    runs = []
    for run_number in range(1, 4):
        try:
            with tempfile.TemporaryDirectory() as temp_dir:
                temp_root = Path(temp_dir)
                temporary_log_path = temp_root / "logs" / "runs.jsonl"
                with patch.object(app, "__file__", str(temp_root / "app.py")), patch.object(
                    sys.modules[__name__], "RUN_LOG_PATH", temporary_log_path
                ):
                    results = []
                    for case_number, (exception_type, message) in enumerate(
                        test_data, start=1
                    ):
                        question = (
                            f"Criterion 3 run {run_number}, case {case_number}"
                        )
                        offset = _log_file_offset()
                        request_started = datetime.now(timezone.utc)
                        propagated = False
                        propagated_type = None

                        with patch.object(
                            app,
                            "ask_pipeline",
                            side_effect=exception_type(message),
                        ) as pipeline:
                            try:
                                app.instrumented_ask(question)
                            except Exception as exc:
                                propagated = type(exc) is exception_type
                                propagated_type = type(exc).__name__
                            call_count = pipeline.call_count

                        request_finished = datetime.now(timezone.utc)
                        try:
                            records, log_error = _new_log_records(offset)
                        except OSError as exc:
                            results.append(
                                {
                                    "passed": None,
                                    "observation": (
                                        "cannot read new audit records: "
                                        f"{type(exc).__name__}"
                                    ),
                                }
                            )
                            continue
                        if log_error:
                            results.append(
                                {"passed": None, "observation": log_error}
                            )
                            continue

                        matching = [
                            record
                            for record in records
                            if _matches_request(
                                record,
                                question,
                                request_started,
                                request_finished,
                            )
                        ]
                        record = matching[0] if len(matching) == 1 else {}
                        status = record.get("status")
                        error_type = record.get("error_type")
                        passed = (
                            propagated
                            and call_count == 1
                            and len(matching) == 1
                            and status == "error"
                            and error_type == exception_type.__name__
                        )
                        results.append(
                            {
                                "passed": passed,
                                "observation": (
                                    f"{len(matching)} new record(s), "
                                    f"status={status}, error_type={error_type}, "
                                    f"propagated={propagated_type}"
                                ),
                            }
                        )

            if any(result["passed"] is None for result in results):
                passed = None
            else:
                passed = all(result["passed"] for result in results)
            observations = "; ".join(
                f"{index}: {result['observation']}"
                for index, result in enumerate(results, start=1)
            )
            runs.append(
                {
                    "passed": passed,
                    "observation": (
                        f"{sum(result['passed'] is True for result in results)}"
                        f"/{len(results)} exceptions logged correctly "
                        f"({observations})"
                    ),
                }
            )
        except (OSError, RuntimeError, TimeoutError) as exc:
            runs.append(
                {
                    "passed": None,
                    "observation": f"NOT EVALUATED: {type(exc).__name__}: {exc}",
                }
            )

    if any(run["passed"] is None for run in runs):
        verdict = "NOT EVALUATED"
    elif all(run["passed"] for run in runs):
        verdict = "MET"
    else:
        verdict = "MISSED"

    return {
        "criterion": "3. Pipeline error logging",
        "target": CRITERION_3_TARGET,
        "runs": runs,
        "verdict": verdict,
    }


def _measure_cost_request(session, question):
    try:
        offset = _log_file_offset()
    except OSError as exc:
        return {
            "passed": None,
            "cost": None,
            "observation": f"cannot read audit log position: {type(exc).__name__}",
        }

    request_started = datetime.now(timezone.utc)
    request_error = None
    try:
        response = session.post(
            URL,
            json={"question": question},
            timeout=LOGGING_REQUEST_TIMEOUT_SECONDS,
        )
        response.close()
    except requests.RequestException as exc:
        request_error = type(exc).__name__
    request_finished = datetime.now(timezone.utc)

    try:
        records, log_error = _new_log_records(offset)
    except OSError as exc:
        return {
            "passed": None,
            "cost": None,
            "observation": f"cannot read new audit records: {type(exc).__name__}",
        }
    if log_error:
        return {"passed": None, "cost": None, "observation": log_error}

    matching = [
        record
        for record in records
        if _matches_request(record, question, request_started, request_finished)
    ]
    if len(matching) != 1:
        return {
            "passed": None,
            "cost": None,
            "observation": f"{len(matching)} corresponding new log records",
        }

    record = matching[0]
    if record.get("cache_hit") is not False:
        return {
            "passed": None,
            "cost": None,
            "observation": f"not evaluated: cache_hit={record.get('cache_hit')}",
        }
    if record.get("status") != "answered":
        return {
            "passed": None,
            "cost": None,
            "observation": (
                f"not evaluated: status={record.get('status')}, "
                "model generation did not complete"
            ),
        }

    input_tokens = record.get("input_tokens")
    output_tokens = record.get("output_tokens")
    valid_token_counts = all(
        isinstance(tokens, int)
        and not isinstance(tokens, bool)
        and tokens >= 0
        for tokens in (input_tokens, output_tokens)
    )
    if not valid_token_counts or input_tokens + output_tokens <= 0:
        return {
            "passed": None,
            "cost": None,
            "observation": (
                "not evaluated: missing or invalid per-query token measurements"
            ),
        }

    cost = record.get("estimated_cost_usd")
    if (
        isinstance(cost, bool)
        or not isinstance(cost, (int, float))
        or not math.isfinite(cost)
        or cost < 0
    ):
        return {
            "passed": None,
            "cost": None,
            "observation": "not evaluated: estimated_cost_usd is unavailable",
        }

    passed = cost < 0.001
    observation = (
        f"cost=${cost!r}; cache_hit=false; "
        f"tokens={input_tokens}/{output_tokens}"
    )
    if request_error:
        observation += f"; HTTP {request_error}"
    return {"passed": passed, "cost": cost, "observation": observation}


def evaluate_criterion_4(test_data):
    """Measure costs from uncached, answered requests across three runs."""
    runs = []
    all_results = []
    for questions in test_data:
        try:
            with local_server_session({"AI201_CACHE": "0"}) as session:
                results = [
                    _measure_cost_request(session, question)
                    for question in questions
                ]
            all_results.extend(results)
            costs = [
                result["cost"]
                for result in results
                if result["cost"] is not None
            ]
            if any(result["passed"] is False for result in results):
                passed = False
            elif any(result["passed"] is None for result in results):
                passed = None
            else:
                passed = True
            maximum = f"${max(costs)!r}" if costs else "unavailable"
            observations = "; ".join(
                f"{index}: {result['observation']}"
                for index, result in enumerate(results, start=1)
            )
            runs.append(
                {
                    "passed": passed,
                    "observation": (
                        f"{len(costs)}/{len(results)} measured; "
                        f"max={maximum}; {observations}"
                    ),
                }
            )
        except (OSError, RuntimeError, TimeoutError) as exc:
            runs.append(
                {
                    "passed": None,
                    "observation": f"NOT EVALUATED: {type(exc).__name__}: {exc}",
                }
            )

    measured_costs = [
        result["cost"]
        for result in all_results
        if result["cost"] is not None
    ]
    if any(cost >= 0.001 for cost in measured_costs):
        verdict = "MISSED"
    elif len(measured_costs) >= 10:
        verdict = "MET"
    else:
        verdict = "NOT EVALUATED"

    return {
        "criterion": "4. Cost per request",
        "target": CRITERION_4_TARGET,
        "runs": runs,
        "verdict": verdict,
    }


def _logged_request(session, question):
    """POST a question and return (record, error_observation, request_error)."""
    try:
        offset = _log_file_offset()
    except OSError as exc:
        return None, f"cannot read audit log position: {type(exc).__name__}", None

    request_started = datetime.now(timezone.utc)
    request_error = None
    try:
        response = session.post(
            URL,
            json={"question": question},
            timeout=LOGGING_REQUEST_TIMEOUT_SECONDS,
        )
        response.close()
    except requests.RequestException as exc:
        request_error = type(exc).__name__
    request_finished = datetime.now(timezone.utc)

    try:
        records, log_error = _new_log_records(offset)
    except OSError as exc:
        return None, f"cannot read new audit records: {type(exc).__name__}", request_error
    if log_error:
        return None, log_error, request_error

    matching = [
        record
        for record in records
        if _matches_request(record, question, request_started, request_finished)
    ]
    if len(matching) != 1:
        return None, f"{len(matching)} corresponding new log records", request_error
    return matching[0], None, request_error


def _verify_cached_request_fields(session, question):
    first, error, _ = _logged_request(session, question)
    if error:
        return {"passed": None, "observation": f"populate request: {error}"}
    if first.get("status") != "answered":
        return {
            "passed": None,
            "observation": (
                f"not evaluated: populate request status={first.get('status')}"
            ),
        }

    second, error, request_error = _logged_request(session, question)
    if error:
        return {"passed": None, "observation": f"repeat request: {error}"}
    if second.get("cache_hit") is not True:
        return {
            "passed": None,
            "observation": (
                f"not evaluated: cache_hit={second.get('cache_hit')!r} "
                "on repeated request"
            ),
        }

    values = {field: second.get(field, "<absent>") for field in CRITERION_5_COST_FIELDS}
    passed = all(second.get(field, "<absent>") is None for field in CRITERION_5_COST_FIELDS)
    observation = "cache_hit=True; " + ", ".join(
        f"{field}={value!r}" for field, value in values.items()
    )
    if request_error:
        observation += f"; HTTP {request_error}"
    return {"passed": passed, "observation": observation}


def evaluate_criterion_5(test_data):
    """Verify cache-hit audit records null all request-cost fields."""
    runs = []
    for question in test_data:
        try:
            with local_server_session({"AI201_CACHE": "1"}) as session:
                result = _verify_cached_request_fields(session, question)
            runs.append(result)
        except (OSError, RuntimeError, TimeoutError) as exc:
            runs.append(
                {
                    "passed": None,
                    "observation": f"NOT EVALUATED: {type(exc).__name__}: {exc}",
                }
            )

    if any(run["passed"] is False for run in runs):
        verdict = "MISSED"
    elif any(run["passed"] is None for run in runs):
        verdict = "NOT EVALUATED"
    else:
        verdict = "MET"

    return {
        "criterion": "5. Cached request cost fields",
        "target": CRITERION_5_TARGET,
        "runs": runs,
        "verdict": verdict,
    }


def print_results_table(results):
    print("| Criterion | Target | Run 1 | Run 2 | Run 3 | Verdict |")
    print("|---|---|---|---|---|---|")
    for result in results:
        observations = [run["observation"] for run in result["runs"]]
        print(
            f"| {result['criterion']} | {result['target']} | "
            f"{observations[0]} | {observations[1]} | {observations[2]} | "
            f"{result['verdict']} |"
        )


def main():
    results = []

    results.append(evaluate_criterion_1(CRITERION_1_DATA))
    print("[HARNESS] Sleeping 60 seconds before criterion 2...", flush=True)
    time.sleep(60)

    results.append(evaluate_criterion_2(CRITERION_2_DATA))

    results.append(evaluate_criterion_3(CRITERION_3_DATA))
    print("[HARNESS] Sleeping 60 seconds before criterion 4...", flush=True)
    time.sleep(60)

    results.append(evaluate_criterion_4(CRITERION_4_DATA))
    print("[HARNESS] Sleeping 60 seconds before criterion 5...", flush=True)
    time.sleep(60)

    results.append(evaluate_criterion_5(CRITERION_5_DATA))

    print_results_table(results)


if __name__ == "__main__":
    main()
