# Deployment

TalentMetric's backend serves the built frontend itself (`backend/server.py` serves `dist/` as static assets alongside `/api/*`), so a single Render web service is the simplest deployment. Vercel is an optional alternative for hosting the frontend separately, proxied to a Render (or any other) backend.

## Render (recommended: one service, backend + frontend)

`render.yaml` defines this as a Blueprint. In the Render dashboard: New → Blueprint → point at this repository.

Before the first deploy, set these secret environment variables (marked `sync: false` in `render.yaml`, so Render will prompt for them):

- `GROQ_API_KEY` and/or `GOOGLE_API_KEY` — at least one, matching `LLM_PROVIDER`.
- `ADZUNA_APP_ID`, `ADZUNA_APP_KEY`.
- `TALENTMETRIC_PUBLIC_ORIGIN` — set this to the exact `https://<service>.onrender.com` URL Render assigns, **after** the first deploy. It protects state-changing API requests from cross-origin pages.

The build installs Python and Node dependencies and runs `npm run build`; the start command binds to Render's `$PORT`. Render's free plan does not support persistent disks, so `render.yaml` does not mount one; the SQLite workspace, checkpoint, and request-ledger databases live on the instance's local (ephemeral) disk at the default `TALENTMETRIC_DATA_DIR` (`.talentmetric`) and are lost on redeploy or when the free instance spins down from inactivity. This is a free-tier limitation, not an application defect. If you're on a paid Render plan, add a disk block back (for example, mount `/var/data` and set `TALENTMETRIC_DATA_DIR=/var/data`) to persist history and the Adzuna call budget across restarts.

## Vercel (optional: frontend only)

Only useful if you want the frontend hosted separately from the backend (for example, Render for the API and Vercel for the static site). `vercel.json` proxies `/api/*` to a backend origin via a rewrite, so the frontend's existing same-origin `fetch('/api/...')` calls keep working unmodified.

Before deploying, edit the `destination` in `vercel.json` to your actual backend URL (Render or otherwise) — Vercel's `vercel.json` does not support environment-variable interpolation in `rewrites`, so the placeholder must be replaced in the file itself. The backend must also have `TALENTMETRIC_PUBLIC_ORIGIN` set to the Vercel domain for the same cross-origin protection to allow it.

This path has not been live-tested end-to-end this session (no Vercel/Render account was available); the Render single-service path is the better-verified option.
