# API reference

Use `/api` on the same origin as the React workspace. The API returns JSON unless the path requests a Markdown export. JSON bodies require `Content-Type: application/json` and a maximum size of 32 KB.

## Browser endpoints

| Method and path | Response |
| --- | --- |
| `GET /api/health` | Service status and `research_ready` |
| `GET /api/session` | Preferences, up to 100 recent runs, configuration blockers, and the local Adzuna budget snapshot. Creates an HTTP-only, same-site browser cookie when needed. |
| `PUT /api/preferences` | Saves and returns preferences for this session. Future runs snapshot these settings. |
| `GET /api/runs` | Session-owned research history |
| `POST /api/runs` | HTTP 202 with a queued run or an identical active run for this session |
| `GET /api/runs/{id}` | Progress, counters, events, pending interrupt, and the report when available |
| `POST /api/runs/{id}/resume` | HTTP 202 when the current interrupt accepts the submitted input |
| `POST /api/runs/{id}/retry` | HTTP 202 with the same run ID when an eligible pre-search model failure is queued for retry |
| `GET /api/runs/{id}/report.json` | Validated report as a JSON attachment |
| `GET /api/runs/{id}/report.md` | The same validated report as a Markdown attachment |

`POST /api/runs` accepts `role` and `location` of 2–120 characters and optional `preferences` up to 1,000 characters. The response includes the UUID in `id`.

Preferences accept `require_approval` (boolean), `default_target` (10–400), and `default_lookback` (7–90 days). A review interrupt returns `pending.id` and either `pending.questions` or `pending.plan`. For clarification, post the following shape with one nonblank string per question.

```json
{"interrupt_id":"INTERRUPT_ID","response":{"answers":["Mechanical engineering"]}}
```

`INTERRUPT_ID` is the value from `pending.id`. To approve the plan as proposed, submit `response: {"plan": null}`. To revise it, submit `plan.titles` with up to five titles, one or two `plan.locations` entries with `country` and `location`, `plan.lookback_days`, and `plan.target_postings`. The date range derives from the UTC run date and lookback.

Runs use `queued`, `running`, `waiting`, `completed`, `partial`, or `failed`. Errors have `error.code` and `error.message`. A missing session receives 401, an inaccessible run receives 404, stale interrupts receive 409, invalid input receives 422, a full queue or exhausted local request budget receives 429, and unavailable provider configuration receives 503. `/api/health` checks local readiness without contacting the providers.

Eligible failed runs include `retry.node` and `retry.available_at` in their response. The retry endpoint takes an empty body and checks run ownership. It returns 429 during cooldown and 409 if the run is ineligible or a retry is already queued. Recovery uses the original checkpoint and requires explicit search-plan approval before any Adzuna requests.

## Adzuna

The jobs tool sends HTTPS `GET /v1/api/jobs/{country}/search/{page}` requests with server-side `app_id`, `app_key`, `what`, `where`, `results_per_page`, `sort_by`, and `max_days_old`. The tool validates the query against the plan before calling the API. The API uses market codes configured in `backend/models.py`. Account permissions and coverage can vary by market. [Adzuna endpoint documentation](https://developer.adzuna.com/activedocs/)

The adapter reads provider `count` separately from the `results` rows and uses each ad’s ID, title, location, company, posting date, redirect URL, and excerpt. Pay uses `salary_min`, `salary_max`, and `salary_is_predicted` with period and currency fields when provided. Query errors carry safe messages. Provider credentials remain server-side.

The ledger reserves outbound attempts atomically and records outcomes without credential-bearing URLs. It blocks duplicate queries within a thread, prevents simultaneous identical outbound requests, and allows one budgeted retry for eligible transient failures. Connection failures and quota responses stop searches early. A query result can include its original fetch time, HTTP attempt count, and cache indicator. Reports include a local budget snapshot. Provider balances come from the developer dashboard.

## Model calls

`ChatGoogleGenerativeAI` uses the Gemini Developer API for clarification, planning, tool choices, batch judgments, and briefing prose. The agent uses native JSON Schema with Pydantic validation for structured responses and `bind_tools()` for model-selected Adzuna queries. Provider failures distinguish key, project access, model, quota, network, and output issues. Run `python -m scripts.check_gemini` for the independent Gemini check and a plan-approval dry run without Adzuna. Keep private applicant or employee information out of the research form. [LangChain Gemini integration](https://docs.langchain.com/oss/python/integrations/chat/google_generative_ai)
