# `dashboard`

Argus marketing & quick-connect website (zero build step — pure HTML/CSS/JS).

## Deploy to Vercel (Website Only)

1. Import `https://github.com/Puneet902/Argus` on Vercel.
2. Either keep the repo root (uses root `vercel.json` -> `outputDirectory: "dashboard"`), **or** set **Root Directory** to `dashboard` (uses `dashboard/vercel.json`).
3. Click **Deploy** — no build command or API keys needed.

## Run Locally

```bash
python -m http.server 8000 --directory dashboard
```
