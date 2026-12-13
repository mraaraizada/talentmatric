# Sample 02 · Engineer, Texas

Live run, thread `ef2f9bad-5ae6-4a16-b723-ddd718fe73ff`, completed `2026-12-13`.

The ambiguous request `Engineer, Texas` paused for clarification via a real LangGraph `interrupt()` before any search plan existed. Answer given: *"Software Engineer, based in Austin, Texas"*. The run resumed on the same thread with `Command(resume=...)` — no new run was created — proceeded through plan approval, Adzuna retrieval, and batch assessment, and reached `status: completed` with full coverage.

- Retrieved: 150, unique valid: 150, assessed: 150 (100% coverage).
- Verified relevant: 93, salary disclosure 29%, 38 postings with verified skills.
- `clarification` in `report.json` records the real question and answer.

`report.json` and `report.md` in this folder are the unedited exports from that live run.
