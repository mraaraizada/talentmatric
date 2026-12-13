# TalentMetric

**AI-Powered Talent Market Scout Agent**  
Evidence-driven hiring intelligence.

TalentMetric turns a role and location into a market brief grounded in live job postings. Open the React workspace to start research, review the agent’s search plan, trace metrics to supporting posts, and export the same validated brief as JSON or Markdown.

![TalentMetric workspace](docs/assets/dashboard.png)

## Run locally

You need Python 3.11 or later, Node.js 20 or later, an LLM provider key, and an Adzuna application ID and key. TalentMetric supports two interchangeable LLM providers through LangChain: Google Gemini (`ChatGoogleGenerativeAI`) and Groq (`ChatGroq`, OpenAI-compatible). Adzuna provides the job advertisements. [LangChain Gemini integration](https://docs.langchain.com/oss/python/integrations/chat/google_generative_ai) · [LangChain Groq integration](https://docs.langchain.com/oss/python/integrations/chat/groq) · [Adzuna search API](https://developer.adzuna.com/docs/search)

1. Install the Python requirements in a virtual environment. These commands use PowerShell from the repository root.

   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   python -m pip install -r requirements.txt
   ```

   On macOS or Linux, activate with `source .venv/bin/activate`.

2. Copy `.env.example` to `.env` if you do not have one. Set `ADZUNA_APP_ID` and `ADZUNA_APP_KEY`. Set `LLM_PROVIDER` to `gemini` (set `GOOGLE_API_KEY`, defaults to model `gemini-3.5-flash-lite`) or `groq` (set `GROQ_API_KEY`, defaults to model `openai/gpt-oss-120b`, with `openai/gpt-oss-20b` as the bundled fallback). `LLM_MODEL` and `LLM_FALLBACK_MODEL` override the provider's default. `LLM_MAX_CONCURRENCY` defaults to two shared model calls in the server. Lower it to one if your project needs fewer concurrent requests. [Gemini model and plan information](https://ai.google.dev/gemini-api/docs/pricing) · [Groq model and rate-limit information](https://console.groq.com/docs/rate-limits)
3. Build the existing React and Vite frontend and start the combined web server.

   ```text
   npm ci
   npm run build
   python -m backend.server
   ```

4. Open [the local workspace](http://127.0.0.1:8000/). In **New Research**, enter a role and location and select **Start research**. Confirm readiness at [the health endpoint](http://127.0.0.1:8000/api/health).

If Windows selects a different Python, use the project interpreter for both installation and startup. For an existing uv virtual environment, run these commands from the project root.

```powershell
$packageCache = Join-Path $env:TEMP 'talentmetric-uv'
uv --cache-dir $packageCache pip install --python .\.venv\Scripts\python.exe -r requirements.txt
uv --cache-dir $packageCache pip check --python .\.venv\Scripts\python.exe
.\.venv\Scripts\python.exe -c "from backend.runner import dependency_issues; problems = dependency_issues(); print(problems or 'Backend imports verified'); raise SystemExit(bool(problems))"
.\.venv\Scripts\python.exe -m backend.server
```

After restarting the server, select **Check connection**. The check loads the required Python imports, including the SQLite checkpointer and preference store, without calling the jobs API.

## Verify Gemini before live research

Run this check with the same Python and `.env` used by the backend.

```powershell
.\.venv\Scripts\python.exe -m scripts.check_gemini
```

The command checks model metadata for the configured key, tries native Pydantic structured output and a model-selected local tool, then verifies request assessment and search planning for **Data Analyst, Bangalore**. It stops at plan approval with zero Adzuna requests. The command reports credential, model, quota, network, and schema failures without including the API key.

`LLM_TIMEOUT_SECONDS` defaults to 60. `LLM_FALLBACK_MODEL` is optional. Set it to a Gemini model available to the same project and rerun the check to validate its metadata. TalentMetric uses a fallback within the original attempt budget for eligible model failures. Project quota and access errors stop the request.

For an eligible failed run, select **Retry search planning** or **Retry request assessment** in Research History. TalentMetric resumes the failed step on the original checkpoint and offers up to two manual retries. The recovered run pauses for plan approval before sending requests to Adzuna. Follow any retry time displayed on the run.

For frontend development, keep the Python server running and use `npm run dev` in a separate terminal. Vite proxies `/api` to the backend on port 8000. The combined server also serves the production build from `dist/`.

## Manage the Adzuna allowance

Check the developer dashboard for the account balance before running samples. Set `ADZUNA_MAX_CALLS` to the evaluation allowance and `ADZUNA_CALLS_USED_ELSEWHERE` to calls outside this workspace. The default settings model a 25-call allowance, limit each run to five outbound attempts, and reserve eight for the interview. The application shows a **local** balance based on its ledger and those settings. Adzuna controls the actual allowance. [Adzuna access terms](https://developer.adzuna.com/docs/terms_of_service)

The ledger persists across restarts. It counts reserved requests conservatively, including retries and transport failures whose provider status may be unknown. An identical active submission opens the existing run, and opening a historical report uses its original evidence. Confirm the report date before using older evidence.

Keep `ADZUNA_CACHE_SECONDS=0` unless your account terms permit caching. When enabled, the cache preserves the original fetch time and reuses only exact matching queries within the configured short window. `ADZUNA_INTERVIEW_MODE=1` makes the local interview reserve available after a server restart. Set this only when you intend to use the reserve.

## Run the assessment examples

1. Run the Gemini check and automated tests. Then start the server with valid credentials and the default plan-review preference.
2. Run each example in its own session using the commands below. The script starts with a target of 20 relevant postings to conserve quota. Review any clarification questions and approve the plan when prompted.

   ```text
   python -m scripts.run_sample 01
   python -m scripts.run_sample 02
   ```

3. Confirm both `report.json` and `report.md` appear for each run in [`samples/`](samples/README.md). The JSON records the clarification, search attempts, and evidence used for the report.

When the providers are unavailable, the sample runner stops with a setup or run status. Samples require completed live runs, the expected clarification behavior, and a successful fresh Adzuna request. Review the provider terms and evidence attribution before publishing reports. See the [sample status](samples/README.md).

## Verify and review

```text
python -m unittest discover -s tests -v
npm run build
```

The Python suite exercises normalization, deduplication, salary calculations, evidence verification, session isolation, resume validation, budget concurrency, retry handling, and cache expiry controls. With the graph dependencies installed, it also runs LangGraph against synthetic providers to verify the SQLite checkpoint round trip, edited plan, retry limit, and analysis of more than 200 postings. Automated tests use synthetic providers and preserve the live allowance.

| Document | Contents |
| --- | --- |
| [Architecture and typed state](docs/architecture.md) | Graph, checkpoint behavior, evidence rules, and confidence thresholds |
| [API reference](docs/api.md) | Browser endpoints, Adzuna requests, and provider configuration |
| [Technical write-up](docs/technical-writeup.md) | Design decisions, failure modes, and next steps |
| [Demo walkthrough](docs/demo-walkthrough.md) | A recording script for the clear and ambiguous runs |
| [Submission verification](docs/submission-verification.md) | Implemented requirements, test results, and live verification blockers |

## Deploy the assessment app

Build `dist/` before deployment. Run one backend process with a writable, persistent `TALENTMETRIC_DATA_DIR` for the checkpoint, workspace, and request ledger databases. For access beyond the local machine, use an HTTPS reverse proxy with authentication. Set `TALENTMETRIC_PUBLIC_ORIGIN` to the external origin and keep provider secrets in the server environment. The browser cookie identifies a workspace session. Access control for a shared deployment belongs at the reverse proxy. Confirm that the deployment matches your Adzuna account terms. [Adzuna API terms](https://developer.adzuna.com/docs/terms_of_service)

`render.yaml` deploys the backend and built frontend together as one Render web service (the simpler, better-verified path). `vercel.json` optionally hosts the frontend alone on Vercel, proxied to a separately hosted backend. See [Deployment](docs/deploy.md) for setup steps and required environment variables for each.

The reports describe their search scope, currency treatment, missing pay data, and provider coverage. Hiring outlook is a planning classification based on observed postings and requirements. Candidate supply and time to fill need separate data.
