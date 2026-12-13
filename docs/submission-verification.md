# Submission verification

TalentMetric serves the assessment workspace locally. The workspace has a verified partial live report for the clear request. The independent Gemini check and the ambiguous live sample remain pending.

## Providers and allowance

- **Jobs** uses Adzuna as requested. The default local ledger allows 17 of the configured 25 calls and holds eight for the interview. Each run can reserve at most five calls. Configure the dashboard allowance and usage outside this workspace before the samples. [Adzuna access terms](https://developer.adzuna.com/docs/terms_of_service)
- **Language model** uses native Gemini through `ChatGoogleGenerativeAI`. The default is `gemini-3.5-flash-lite`. The adapter uses Pydantic validation and tool bindings on the Gemini Developer API. [LangChain Gemini integration](https://docs.langchain.com/oss/python/integrations/chat/google_generative_ai)
- The installed Gemini adapter builds the native schema and tool requests in fixture tests. The independent metadata probe failed with `httpx.ConnectError` before receiving an HTTP response. A separate live Bangalore run reached report generation in the application. The local Adzuna ledger recorded five successful requests from that run, with 12 calls available locally and eight held for the interview.
- The live report for **Data Analyst, Bangalore** passed Pydantic validation and both export renderers. The run proceeded directly to plan approval, then retrieved 207 rows, assessed 125 postings, and verified 25 relevant postings. The five-request cap stopped further retrieval before the run reached its target of 80 relevant postings. The report is marked partial.
- The [live research audit](live-research-audit.md) documents errors in the original role and skill labels, the compensation sensitivity, and the report and timeline corrections. The archived report remains available for inspection.

## Assessment coverage

| Requirement | Evidence and verification status |
| --- | --- |
| Typed `StateGraph`, conditional clarification and broadening, `interrupt()`, same-thread `Command`, `SqliteSaver` | Fixture tests exercise the installed LangGraph and SQLite, including same-thread recovery after a failed planning node, stale interrupts, and incomplete input. |
| Model-selected LangChain jobs tool and genuine Adzuna postings | Implemented in `backend/agent.py` and `backend/sources.py`. Fixture tests cover request controls. The live Bangalore run recorded five successful Adzuna requests. |
| Deduplication, relevance evidence, bounded broadening, and concurrent assessment above 200 postings | Deterministic validation and LangGraph fixture tests passed, including bounded broadening and assessment of 260 postings. |
| Salary median and quartiles, disclosure, skill counts, confidence, and one hiring outlook | Deterministic tests passed. Multiple currencies stay separate. The outlook uses demand signals and posted requirements. |
| Pydantic market brief and JSON and Markdown exports | HTTP fixture tests verified both exports from the same validated report. An integrity test rejects unsupported evidence counts. |
| React workspace, plan approval, `Send` fan-out, model recovery, and `SqliteStore` preferences | The React production build passed. LangGraph and HTTP fixture tests cover approval, fan-out, same-thread recovery, and saved preferences. Live provider verification remains pending. |
| Deployment and public repository preparation | The server serves the production build, and the repository ignores `.env` and runtime state. A shared deployment requires authentication at the reverse proxy, persistent storage, and permitted provider access. |

## Verification commands

```text
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
python -m scripts.check_gemini
npm ci
npm run build
python -m backend.server
python -m scripts.run_sample 01
python -m scripts.run_sample 02
```

The Python suite passed 50 tests in the project virtual environment. LangGraph and SQLite cases use fixture providers to cover approval, checkpoint recovery, 260-posting batch processing, malformed replies, provider failures, and local budget exhaustion. The compiled React workspace also passed a DOM smoke check using the saved Bangalore report. Run the independent Gemini check from the environment that hosts the server before starting another live sample.

The [sample log](../samples/README.md) records each blocked run. The account balance and access checks should precede the resumed live validation. Published sample data must satisfy the provider’s attribution and access terms. [Adzuna API terms](https://developer.adzuna.com/docs/terms_of_service)
