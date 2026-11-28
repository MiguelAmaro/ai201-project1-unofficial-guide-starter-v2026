# Acceptance criteria — The Unofficial Guide

Five criteria that say what "working" means for this system, written in unit 1
**before** any results existed.

An acceptance criterion names a target: a number, a count, a rate, or something
a person could plainly observe. *"Retrieval works"* is an opinion. *"For at
least 4 of my 5 test questions, the top results include a chunk containing the
answer"* is a criterion.

Under each one, write a sentence or two on **why that target** and not a
stricter or looser one. A reason that says something about your corpus or your
pipeline earns credit; *"80% seemed reasonable"* does not.

> Missing your own targets next unit costs you nothing. Setting a target so
> easy you can't miss it does.
1. For at least 4 of my 5 test questions, the retrieved chunks include one
   that contains the answer.
2. Every answer the system produces names at least one source document.
3. When I ask a question my documents clearly don't cover, the relevance gate
   stops it and the system returns "I don't have enough information about
   that" — in at least 4 of 5 tries.
4. At least 4 of 5 sampled chunks should preserve a complete topic or thought
   without cutting a sentence in the middle.
5. For at least 4 of my 5 in-scope questions, the system should identify at
   least one destination related to the information in the answer.


---

## 1. Retrieved chunks contain the answer

For at least 4 of my 5 test questions, the retrieved chunks include one that
contains the answer.

**Why this target:**
<!-- e.g. "One of my questions is about a topic only two documents mention, so
     I expect that one to be hard." -->
 Information about a destination can be in destination specific guides, regional guides, or topic specific guides.I expect the correct information to appear in the retrieved chunks for most questions, but not necessarily every question.
---

## 2. Every answer names a source

Every answer the system produces names at least one source document.

**Why this target:**
<!-- Why all five and not four? What about your setup makes that achievable —
     or what would have to go wrong for it not to be? -->
The corpus contains overlapping information across destination guides and
regional topic guides. Naming a source lets the user trace the answer back to
the document that supplied the information.
---

## 3. The relevance gate stops out-of-corpus questions

When I ask a question my documents clearly don't cover, the relevance gate
stops it and the system returns "I don't have enough information about that" —
in at least 4 of 5 tries.

<!-- The five questions are the ones in `OUT_OF_SCOPE` at the bottom of
     `questions.py`, and `run_eval.py` puts them through the gate and writes
     what happened into your run log. Swap them for your own if you'd rather —
     just keep five of them, or the "4 of 5" above has nothing to be 4 of. -->

**Why this target:**
<!-- What did your distances look like when you set the cutoff in Milestone 4?
     Was there a clean gap, or did the two groups overlap? -->
The corpus only covers travel information for a limited set of destinations and
topics. Questions outside those destinations or topics should not be answered
from weakly related chunks. I chose 4 of 5 because similarity between an
out-of-scope question and unrelated travel text may occasionally cause the
relevance gate to pass a result.
---

## 4. Something about your chunks

<!-- YOU WRITE THIS ONE.

     How would you know if your chunks were the right size? Name something
     countable or observable.

     Examples of the right shape — don't copy these, they should come from
     what you actually saw in Milestone 3:
       - "At least 4 of 5 sampled chunks read as a complete thought, with no
          sentence cut in half at either end."
       - "No chunk is shorter than 200 characters, since anything below that
          in my corpus turned out to be a heading with no content under it." -->

At least 4 of 5 sampled chunks should preserve a complete topic or thought
   without cutting a sentence in the middle.

**Why this target:**
The corpus is already organized into Markdown sections such as "Getting there",
"Getting around", "Eat and drink", "What to see", and "When to go". These
sections usually contain one coherent travel topic, so preserving those
boundaries should keep related information together. I allow 1 of 5 to fail
because some sections may be too large and require an additional split.

---

## 5. Your choice

<!-- YOU WRITE THIS ONE TOO.

     Pick something you actually care about getting right. It could be about
     speed, about refusals, about a particular kind of question your corpus
     handles badly, about source attribution being correct rather than merely
     present — anything, as long as it names a number or an observable
     outcome. -->

For at least 4 of my 5 in-scope questions, the system should identify at
   least one destination related to the information in the answer.

**Why this target:**
The purpose of the corpus is to help users make travel decisions across several
destinations. Information is often organized by a travel need, such as
accessibility, food, walking, or season, and those documents compare multiple
destinations. A useful answer should therefore connect the retrieved information
back to at least one relevant destination. I chose 4 of 5 because some factual
questions may retrieve useful information without clearly supporting a
destination recommendation.



---

<!-- ─────────────────────────────────────────────────────────────────────────
     UNIT 2 — read this before you change anything above.

     If a criterion turns out to be BROKEN rather than merely unmet, you can
     revise it, and that earns credit. But never delete or edit the original
     line. Add the revision underneath it, like this:

         ## 1. Retrieved chunks contain the answer

         For at least 4 of my 5 test questions, the retrieved chunks include
         one that contains the answer.

         **Why this target:** ...

         > **Revised in unit 2:** For at least 4 of 5 questions, the top three
         > results contain the answer.
         >
         > **Why revised:** I couldn't judge "the chunks include one that
         > contains the answer" the same way twice — I scored two questions
         > differently on Monday than on Wednesday. The new version is
         > something I can actually check.

     That's a revision because the criterion couldn't be MEASURED.

     Lowering a target because you missed it is not a revision, and it costs
     you the point:

         ✗ "I said 4 of 5 but got 2 of 5, so 2 of 5 is more realistic."

     A number you missed stays where it is, gets diagnosed, and gets a fix
     attempted. That's where the points are.

     The whole reason the originals stay visible is so someone can see what you
     said before you knew the answer.
     ───────────────────────────────────────────────────────────────────────── -->


### Capstone

## 1. Deployed endpoint answers under 5 seconds

The HTTP `/ask` endpoint returns a valid response in under 5 seconds for 100%
of test requests (or times out gracefully with an error).

**Why this target:**
Response latency under 5 seconds is not perceived negatively by users. The
pipeline latency (`duration_ms` in the audit log, measured with `time.perf_counter()`)
must include the retrieval gate and prompt callbacks but excludes final printing
and log writing. At 5 seconds, users do not experience undue frustration, and
the system can serve multiple concurrent requests within typical web server
timeouts.

---

## 2. All requests produce exactly one audit log record

Every CLI question (`python app.py ask`) and every valid HTTP POST `/ask`
request must produce exactly one JSONL record in `logs/runs.jsonl`, including
answered, refused, and error cases. Invalid HTTP requests without a question do
not run the pipeline and do not produce a record.

**Why this target:**
Complete audit logging is required for observability. Every query — whether it
succeeded, was refused, or failed — must be traceable in the log so that system
behavior can be reproduced, costs audited, and performance analyzed. The 100%
target ensures no queries are lost.

---

## 3. Error messages contain the model API's explanation

When the Gemini API is unavailable or rejects a request, the error record
(`status: "error"`) must include the original API exception message in the
`error_type` field (the exception class name, e.g., `APIError`,
`RateLimitError`) for 100% of error cases.

**Why this target:**
Observability into failure modes depends on understanding *why* the model is
unavailable. The API's own error message (class name and any available context)
tells operators whether the issue is a quota, rate limit, authentication
failure, or service outage. Capturing the error type lets on-call engineers
route the problem to the right team.

---

## 4. Cost per request stays below $0.001 USD

Each non-cached, non-refused query (`estimated_cost_usd` including input and
output tokens) must stay below $0.001 per request. For at least 10 sampled
requests, the highest observed cost is under $0.001 (the actual highest measured
was $0.000429).

**Why this target:**
The system is designed to answer narrow questions about travel destination
guides. These are fact lookups with bounded context (5–10 retrieved chunks, a
modest prompt). Token counts are small, so costs should be trivial. A $0.001
budget ensures that even if pricing changes slightly or token counts rise due
to longer docs, the system remains economical to operate. The 10-sample baseline
shows this target is achievable.

---

## 5. Cached requests do not populate cost columns

For cached requests (`cache_hit: true`), the cost-related fields
(`input_tokens`, `output_tokens`, `input_price_per_1m_usd`, `output_price_per_1m_usd`,
`estimated_cost_usd`) must be `null` or zero; they must not be populated as if
a model call occurred.

**Why this target:**
Cached requests bypass the Gemini API entirely and consume zero tokens. Populating
cost columns with meaningful values would be semantically misleading — the
request did not incur any API charges. Nulling these fields makes the audit log
accurate and prevents double-counting cached responses as if they were billable
API calls.

| Criterion | Target | Run 1 | Run 2 | Run 3 | Verdict |
|---|---|---|---|---|---|
| 1. Endpoint latency | The HTTP `/ask` endpoint returns a valid response in under 5 seconds for 100% of test requests (or times out gracefully with an error). | 3/3 requests met target (HTTP 200, 2240.95 ms; HTTP 200, 517.29 ms; HTTP 200, 601.34 ms) | 3/3 requests met target (HTTP 200, 2378.66 ms; HTTP 200, 544.95 ms; HTTP 200, 724.96 ms) | 3/3 requests met target (HTTP 200, 2402.64 ms; HTTP 200, 589.16 ms; HTTP 200, 672.23 ms) | MET |
| 2. Audit log completeness | Every CLI question (`python app.py ask`) and every valid HTTP POST `/ask` request must produce exactly one JSONL record in `logs/runs.jsonl`, including answered, refused, and error cases. Invalid HTTP requests without a question do not run the pipeline and do not produce a record. | 3/3 requests logged exactly once (1: 1 matching new record(s); 2: 1 matching new record(s); 3: 1 matching new record(s)) | 3/3 requests logged exactly once (1: 1 matching new record(s); 2: 1 matching new record(s); 3: 1 matching new record(s)) | 3/3 requests logged exactly once (1: 1 matching new record(s); 2: 1 matching new record(s); 3: 1 matching new record(s)) | MET |
| 3. Pipeline error logging | For 100% of injected failures, the new log record has status='error' and error_type equal to the originating exception class name. | 3/3 exceptions logged correctly (1: 1 new record(s), status=error, error_type=RuntimeError, propagated=RuntimeError; 2: 1 new record(s), status=error, error_type=ValueError, propagated=ValueError; 3: 1 new record(s), status=error, error_type=TimeoutError, propagated=TimeoutError) | 3/3 exceptions logged correctly (1: 1 new record(s), status=error, error_type=RuntimeError, propagated=RuntimeError; 2: 1 new record(s), status=error, error_type=ValueError, propagated=ValueError; 3: 1 new record(s), status=error, error_type=TimeoutError, propagated=TimeoutError) | 3/3 exceptions logged correctly (1: 1 new record(s), status=error, error_type=RuntimeError, propagated=RuntimeError; 2: 1 new record(s), status=error, error_type=ValueError, propagated=ValueError; 3: 1 new record(s), status=error, error_type=TimeoutError, propagated=TimeoutError) | MET |
| 4. Cost per request | Each non-cached, non-refused query (`estimated_cost_usd` including input and output tokens) must stay below $0.001 per request. For at least 10 sampled requests, the highest observed cost is under $0.001 (the actual highest measured was $0.000429). | 4/4 measured; max=$0.000257; 1: cost=$0.00021909999999999999; cache_hit=false; tokens=522/25; 2: cost=$0.0002318; cache_hit=false; tokens=431/41; 3: cost=$0.00021499999999999997; cache_hit=false; tokens=500/26; 4: cost=$0.000257; cache_hit=false; tokens=515/41 | 4/4 measured; max=$0.0003641; 1: cost=$0.0002318; cache_hit=false; tokens=431/41; 2: cost=$0.00020999999999999998; cache_hit=false; tokens=500/24; 3: cost=$0.000257; cache_hit=false; tokens=515/41; 4: cost=$0.0003641; cache_hit=false; tokens=522/83 | 4/4 measured; max=$0.0003641; 1: cost=$0.00023659999999999998; cache_hit=false; tokens=522/32; 2: cost=$0.00021499999999999997; cache_hit=false; tokens=500/26; 3: cost=$0.000277; cache_hit=false; tokens=515/49; 4: cost=$0.0003641; cache_hit=false; tokens=522/83 | MET |
| 5. Cached request cost fields | For cached requests (`cache_hit: true`), the request-cost fields (`input_tokens`, `output_tokens`, `input_price_per_1m_usd`, `output_price_per_1m_usd`, `estimated_cost_usd`) must be null because model generation is bypassed. | cache_hit=True; input_tokens=0, output_tokens=0, input_price_per_1m_usd=0.3, output_price_per_1m_usd=2.5, estimated_cost_usd=0.0 | cache_hit=True; input_tokens=0, output_tokens=0, input_price_per_1m_usd=0.3, output_price_per_1m_usd=2.5, estimated_cost_usd=0.0 | cache_hit=True; input_tokens=0, output_tokens=0, input_price_per_1m_usd=0.3, output_price_per_1m_usd=2.5, estimated_cost_usd=0.0 | MISSED || Criterion | Target | Run 1 | Run 2 | Run 3 | Verdict |
|---|---|---|---|---|---|
| 1. Endpoint latency | The HTTP `/ask` endpoint returns a valid response in under 5 seconds for 100% of test requests (or times out gracefully with an error). | 3/3 requests met target (HTTP 200, 2240.95 ms; HTTP 200, 517.29 ms; HTTP 200, 601.34 ms) | 3/3 requests met target (HTTP 200, 2378.66 ms; HTTP 200, 544.95 ms; HTTP 200, 724.96 ms) | 3/3 requests met target (HTTP 200, 2402.64 ms; HTTP 200, 589.16 ms; HTTP 200, 672.23 ms) | MET |
| 2. Audit log completeness | Every CLI question (`python app.py ask`) and every valid HTTP POST `/ask` request must produce exactly one JSONL record in `logs/runs.jsonl`, including answered, refused, and error cases. Invalid HTTP requests without a question do not run the pipeline and do not produce a record. | 3/3 requests logged exactly once (1: 1 matching new record(s); 2: 1 matching new record(s); 3: 1 matching new record(s)) | 3/3 requests logged exactly once (1: 1 matching new record(s); 2: 1 matching new record(s); 3: 1 matching new record(s)) | 3/3 requests logged exactly once (1: 1 matching new record(s); 2: 1 matching new record(s); 3: 1 matching new record(s)) | MET |
| 3. Pipeline error logging | For 100% of injected failures, the new log record has status='error' and error_type equal to the originating exception class name. | 3/3 exceptions logged correctly (1: 1 new record(s), status=error, error_type=RuntimeError, propagated=RuntimeError; 2: 1 new record(s), status=error, error_type=ValueError, propagated=ValueError; 3: 1 new record(s), status=error, error_type=TimeoutError, propagated=TimeoutError) | 3/3 exceptions logged correctly (1: 1 new record(s), status=error, error_type=RuntimeError, propagated=RuntimeError; 2: 1 new record(s), status=error, error_type=ValueError, propagated=ValueError; 3: 1 new record(s), status=error, error_type=TimeoutError, propagated=TimeoutError) | 3/3 exceptions logged correctly (1: 1 new record(s), status=error, error_type=RuntimeError, propagated=RuntimeError; 2: 1 new record(s), status=error, error_type=ValueError, propagated=ValueError; 3: 1 new record(s), status=error, error_type=TimeoutError, propagated=TimeoutError) | MET |
| 4. Cost per request | Each non-cached, non-refused query (`estimated_cost_usd` including input and output tokens) must stay below $0.001 per request. For at least 10 sampled requests, the highest observed cost is under $0.001 (the actual highest measured was $0.000429). | 4/4 measured; max=$0.000257; 1: cost=$0.00021909999999999999; cache_hit=false; tokens=522/25; 2: cost=$0.0002318; cache_hit=false; tokens=431/41; 3: cost=$0.00021499999999999997; cache_hit=false; tokens=500/26; 4: cost=$0.000257; cache_hit=false; tokens=515/41 | 4/4 measured; max=$0.0003641; 1: cost=$0.0002318; cache_hit=false; tokens=431/41; 2: cost=$0.00020999999999999998; cache_hit=false; tokens=500/24; 3: cost=$0.000257; cache_hit=false; tokens=515/41; 4: cost=$0.0003641; cache_hit=false; tokens=522/83 | 4/4 measured; max=$0.0003641; 1: cost=$0.00023659999999999998; cache_hit=false; tokens=522/32; 2: cost=$0.00021499999999999997; cache_hit=false; tokens=500/26; 3: cost=$0.000277; cache_hit=false; tokens=515/49; 4: cost=$0.0003641; cache_hit=false; tokens=522/83 | MET |
| 5. Cached request cost fields | For cached requests (`cache_hit: true`), the request-cost fields (`input_tokens`, `output_tokens`, `input_price_per_1m_usd`, `output_price_per_1m_usd`, `estimated_cost_usd`) must be null because model generation is bypassed. | cache_hit=True; input_tokens=0, output_tokens=0, input_price_per_1m_usd=0.3, output_price_per_1m_usd=2.5, estimated_cost_usd=0.0 | cache_hit=True; input_tokens=0, output_tokens=0, input_price_per_1m_usd=0.3, output_price_per_1m_usd=2.5, estimated_cost_usd=0.0 | cache_hit=True; input_tokens=0, output_tokens=0, input_price_per_1m_usd=0.3, output_price_per_1m_usd=2.5, estimated_cost_usd=0.0 | MISSED |