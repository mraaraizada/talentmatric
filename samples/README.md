# Live assessment samples

| Sample | Request | Status |
| --- | --- | --- |
| [01 · Clear request](01-clear/README.md) | Data Analyst, Bangalore | Partial report verified in the application workspace |
| [02 · Ambiguous request](02-ambiguous/README.md) | Engineer, Texas | Pending the live Gemini check |

The independent Gemini metadata check failed with a connection refusal before Google returned an HTTP response. A separate live Bangalore run reached approval without clarification and generated a validated partial report. It used five successful Adzuna calls and verified 25 relevant postings. The report is available in the application's research history. Review provider terms before including its exports in a public repository. The provider-side balance remains unverified. Synthetic test inputs live in `tests/`.

After installing dependencies, run `python -m scripts.check_gemini`. Once it succeeds, run `python -m scripts.run_sample 01` and `python -m scripts.run_sample 02` from the repository root. Use a fresh Adzuna response on each run. The runner writes both exports after a completed run. Reports include original scope, clarification, attempts, evidence references, and request usage. Review evidence and attribution before publishing an export. [Adzuna API terms](https://developer.adzuna.com/docs/terms_of_service)
