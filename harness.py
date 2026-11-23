
import csv
import time
from pathlib import Path

import requests

URL = "http://127.0.0.1:5000/ask"

QUESTIONS = [
    "Which town has multiple pubs?",
    "Which town is easiest to navigate with limited mobility?",
    "When should I visit Pellew Sands to avoid crowds?",
    "Which walks lead to a lighthouse?",
    "Which town has a bakery?",
    "What attractions are available in Kestrelford?",
    "Which locations are suitable for families?",
    "What outdoor activities are available?",
    "Which towns have accessible walking routes?",
    "What places are recommended for a quiet visit?",
]

OUTPUT = Path("logs/harness_results.csv")


def main():
    # Prevent accidental duplicate questions.
    assert len(QUESTIONS) == len(set(QUESTIONS)), (
        "Duplicate questions found in QUESTIONS"
    )

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)

    with OUTPUT.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(
            file,
            fieldnames=[
                "question",
                "http_status",
                "elapsed_ms",
                "answer",
                "error",
            ],
        )
        writer.writeheader()

        for i, question in enumerate(QUESTIONS, start=1):
            print(f"[{i}/{len(QUESTIONS)}] {question}")

            start = time.perf_counter()

            try:
                response = requests.post(
                    URL,
                    json={"question": question},
                    timeout=30,
                )

                elapsed_ms = (time.perf_counter() - start) * 1000

                response.raise_for_status()
                data = response.json()

                writer.writerow({
                    "question": question,
                    "http_status": response.status_code,
                    "elapsed_ms": round(elapsed_ms, 2),
                    "answer": data.get("answer"),
                    "error": "",
                })

                print(f"  HTTP {response.status_code} | {elapsed_ms:.0f} ms")

            except requests.RequestException as exc:
                writer.writerow({
                    "question": question,
                    "http_status": getattr(
                        getattr(exc, "response", None),
                        "status_code",
                        "",
                    ),
                    "elapsed_ms": round(
                        (time.perf_counter() - start) * 1000, 2
                    ),
                    "answer": "",
                    "error": str(exc),
                })

                print(f"  ERROR: {exc}")

    print(f"\nResults saved to {OUTPUT}")


if __name__ == "__main__":
    main()
