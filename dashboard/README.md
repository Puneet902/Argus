# Argus website

Plain HTML, CSS and JavaScript. There's nothing to build.

## Put it on Vercel

1. On [vercel.com/new](https://vercel.com/new), import the Argus repository from GitHub.
2. Set **Root Directory** to `dashboard`. Only this folder is then published.
3. Click **Deploy**. The other settings come from `vercel.json`, and no keys are needed.

Every push to `main` updates the site.

## Run it on your computer

```bash
python -m http.server 8000 --directory dashboard
```

## The installers

`claude-code.ps1`, `claude-code.sh` and the others are what the command on the site downloads. Each one installs Argus and runs `argus setup` for that agent.
