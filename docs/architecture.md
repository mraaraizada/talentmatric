# Architecture and typed state

TalentMetric keeps the React 19 and Vite 5 frontend, with hash navigation, Acid colours, tactile buttons, the hero frame, the bento layout, and the evidence carousel. The frontend submits research requests to a Python HTTP API and polls the run projection for checkpoint-backed progress.

```mermaid
flowchart TD
    UI[React workspace] --> API[Python API and worker queue]
    API --> A[Assess request]
    A -->|Ambiguous| C[Clarification interrupt]
    C -->|Same thread resumes| A
    A -->|Clear| P[Draft search plan]
    P -->|Review enabled| H[Plan approval interrupt]
    H -->|Approve or edit| S[Model selects Adzuna queries]
    P -->|Review disabled| S
    S --> Q[Reserve request and check cache]
    Q --> F[Validate and deduplicate postings]
    F -->|New candidates| B[Parallel LangGraph Send batches]
    F -->|No new candidates| G[Assess coverage]
    B --> G
    G -->|Unassessed postings remain, bounded rounds left| RA[Reassess: re-dispatch only unassessed postings]
    RA --> B
    G -->|Insufficient and within budget| W[Broaden titles or date range]
    W --> S
    G -->|Target met or stop condition| R[Validate MarketBrief and export]
    R -->|Still unassessed after stopping, status partial| RT[User-triggered Resume Analysis retry]
    RT --> RA
    API <--> D[(Workspace SQLite)]
    A -. LangGraph checkpoints .-> K[(Checkpoint SQLite)]
    C -.-> K
    H -.-> K
    B -.-> K
```

## State and persistence

`backend/agent.py` defines `AgentState` as a `TypedDict`. Pydantic validates data at API, provider, model, and report boundaries. The graph persists JSON-compatible versions of the validated values.

| State fields | Meaning |
| --- | --- |
| `thread_id`, `as_of` | Run UUID and UTC date anchored when research begins |
| `request`, `preferences` | Original hiring request and run-time preference snapshot |
| `questions`, `clarification` | Pending targeted questions and accumulated question/answer pairs, capped at three |
| `plan`, `scope_reason` | Current approved or broadened plan and its rationale |
| `attempts` | Search scope, date bounds, per-query totals and errors, and retrieval counts |
| `postings`, `pending` | Deduplicated valid postings and the new postings to assess in this attempt |
| `batches` | Assessed IDs, verified evidence, and per-posting exclusion reasons merged by an additive reducer across `Send` workers |
| `notes`, `error`, `report` | Additive run notes, a safe failure message, and the validated final brief |
| `reassess_rounds`, `model_retry`, `model_retry_count` | Bounded same-run reassess loop counter (capped at 4), and the cross-request retry handshake used by the Resume Analysis action |

`SqliteSaver` saves the execution graph by `thread_id`. Clarification and plan review nodes call `interrupt()`. The API validates the payload and compares the interrupt ID before it queues `Command(resume={interrupt_id: response})` on the same thread. A stale response receives HTTP 409. The worker uses synchronous checkpoint durability. On a server restart, it requeues interrupted worker jobs and reconciles them against the latest checkpoint. A provider call in progress at the time of a crash may repeat. [LangGraph interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts) · [Checkpoint savers](https://reference.langchain.com/python/langgraph/checkpoints)

`workspace.sqlite3` stores browser-owned history, progress, preferences, and report projections. `checkpoints.sqlite3` stores the execution itself. `SqliteStore` keeps LangGraph preferences namespaced by a hashed browser-session token. The workspace can save setup preferences to a simple SQLite table before the graph dependencies are available. [LangGraph SQLite store](https://github.com/langchain-ai/langgraph/blob/main/libs/checkpoint-sqlite/langgraph/store/sqlite/base.py)

## Search and analysis bounds

- The model chooses from available title and location combinations through `bind_tools()` and the LangChain `search_jobs` tool. The tool maps allowed choices to Adzuna and controls page numbers and query parameters.
- Searches use up to three attempts, 12 page selections per attempt, 50 results per page, and 650 unique valid postings per run. The persistent ledger applies the stricter configured global and run allowances before HTTP dispatch. Broadening preserves the geographic scope and stops when the budget is exhausted. The report records each scope, provider count, fetch time, and local budget snapshot.
- The agent caps each posting excerpt at 2,600 characters and dispatches up to 20 postings or approximately 24,000 serialized characters per batch. Each batch assessment call retries up to three times, honoring the provider's `Retry-After` value up to 40 seconds. Malformed replies and unretryable failures trigger a smaller-pass attempt and record an explicit per-batch `completed`/`failed` status. Model calls (Gemini or Groq, selected by `LLM_PROVIDER`) share a configurable concurrency limit of two by default. Quota, access, and connection failures stop repeated model calls during a short, provider-reported cooldown.
- If postings remain unassessed after a batch failure, `assess_coverage` routes to a bounded `reassess` loop (up to four rounds) that re-dispatches only the still-unassessed postings, reusing already-fetched data with no new Adzuna calls. If the provider's cooldown is too long to wait out inside one request (or the loop's rounds are exhausted), the run finishes honestly as `status: partial` rather than hanging or fabricating coverage. A `partial` run with postings still unassessed exposes a `retry` action (the same "Retry request assessment" affordance used for early-stage failures); triggering it resumes the identical checkpointed thread at the `reassess` node, so completed work and already-fetched postings are never discarded and no new jobs-API search is issued.
- Relevance uses the role's main duties with a supporting source quote. Skill quotes use the description and exclude role labels. The report counts each skill once per posting. Rows with missing, truncated, or unclear descriptions can reduce coverage.

## Metrics and confidence

Demand reports raw retrieved rows, unique valid postings, assessed postings, and verified relevant postings separately. Provider totals belong to individual queries and can overlap. Weekly buckets start on Monday. Employer and title counts group case- and punctuation-normalized names.

Pay stays grouped by currency and source flag. The service annualizes monthly and hourly bounds with 12 months and 2,080 hours. Single-bound rows contribute to the observed range and coverage. Percentiles use linearly interpolated complete-range midpoints. An employer-disclosed group can receive a recommended interquartile band at Medium or High confidence. The provider’s non-predicted flag acts as the disclosure proxy.

| Metric | High | Medium |
| --- | --- | --- |
| Demand | At least 100 verified postings, at least 90% assessment coverage, and at least two successful query scopes | At least 25 verified postings and 75% assessment coverage |
| Compensation | At least 40 complete disclosed ranges, 40% group disclosure, and P75 within twice P25 | At least 10 complete disclosed ranges, 15% coverage, and P75 within four times P25 |
| Skills | At least 60 postings with verified skills and 75% excerpt coverage | At least 20 postings with verified skills and 50% excerpt coverage |
| Overall | Reserved for stronger source coverage | A completed run with at least Medium demand confidence |

Remaining cases use Low. For outlook, fewer than 30 relevant records or Low demand confidence yields a Low-confidence Competitive baseline. With stronger evidence, Hard to fill requires at least ten employers, at least 40% of ads from the last seven days, and at least 35% of ads combining three technical skills that each appear in at least 25% of the sample. Favourable requires recent activity below 25% and the combination signal below 20%. Otherwise the result is Competitive. Outlook caps confidence at Medium because postings measure demand and advertised requirements. Candidate supply requires another source.
