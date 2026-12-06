# Deploying MuleNet (free)

The API runs on Render, the web app on Vercel. Both have free plans and deploy from GitHub.

## 1. Push to GitHub

```bash
cd mulenet
git init
git add .
git commit -m "MuleNet: graph-based money-mule detection workbench"
git branch -M main
git remote add origin https://github.com/<your-username>/mulenet.git
git push -u origin main
```

Create the empty repository first at github.com/new (no README, no .gitignore). `data/`, `models/`, `.venv/` and `node_modules/` are git-ignored; the data is regenerated on the server.

## 2. API on Render

1. render.com → sign in with GitHub → **New** → **Blueprint** → pick the `mulenet` repo.
2. Render reads `render.yaml`: it installs the requirements, runs `python run_pipeline.py` (builds the data and models, about 2 minutes) and starts the API.
3. When it shows **Live**, open `https://<service>.onrender.com/api/health`. You should see `{"status":"ok", ...}`.

The free plan sleeps after 15 minutes without traffic. The first request after that takes about a minute to wake it, so open the API link a minute before a demo.

## 3. Web app on Vercel

1. vercel.com → sign in with GitHub → **Add New** → **Project** → import `mulenet`.
2. **Root Directory**: `web`. Framework preset: Vite (detected).
3. **Environment Variables**: `VITE_API_URL` = your Render URL, e.g. `https://mulenet-api.onrender.com` (no trailing slash).
4. **Deploy**. Open the `.vercel.app` link.

## 4. Finish

Put both links at the top of `README.md`, commit and push. Vercel and Render redeploy automatically on every push.
