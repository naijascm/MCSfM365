# Copilot instructions — MCS Web App

This file gives GitHub Copilot (and any AI agent) the ground rules for working in this
repository. Keep it short and practical — it's read on every request.

## What this project is

A small web application built with **FastAPI** (Python), **Jinja2** templates, and plain
**HTML/CSS**. Entry point is `app/main.py`; pages live in `app/templates/`, styles in
`app/static/css/`.

Run it locally with the helper script, which frees a stale port first and starts
with live-reload:

```powershell
.\run.ps1            # http://localhost:8000
.\run.ps1 -Port 8010 # use a different port
```

Or directly:

```bash
uvicorn app.main:app --reload
```

## Branching policy (most important)

- **Never commit directly to `main`.** `main` is protected: changes land only through a
  **pull request** with **at least one approving review**.
- **Every task gets its own branch**, named:

  ```
  user/<alias>/<feature>
  ```

  lowercase, hyphenated, one task per branch — e.g. `user/t-jsmith/login-page`.
- When work is ready: commit, push the branch, and open a **pull request into `main`**.
  A teammate (not the author) reviews and approves it before it merges.
- See [`BRANCHING.md`](../BRANCHING.md) for the full step-by-step flow.

When Copilot proposes changes, it should assume work happens on a feature branch and
**should not** suggest committing or pushing to `main`.

## How to work here (guidance for AI-assisted development)

- **Small, iterative steps.** Prefer one focused change at a time — add a route, a
  template, or a style — then run the app and confirm it works before moving on. Do not
  scaffold large multi-file features in a single shot.
- **Explain before editing.** When asked for a change, briefly say what you'll do and
  which files you'll touch, then make the edit.
- **Match the existing stack.** Use FastAPI routes in `app/main.py`, Jinja2 templates in
  `app/templates/`, and CSS in `app/static/css/`. Don't introduce new frameworks or
  dependencies without being asked; if a new package is truly needed, add it to
  `requirements.txt`.
- **Keep it runnable.** After a change, the app should still start with `.\run.ps1`
  (or `uvicorn app.main:app --reload`) and serve `http://localhost:8000`.
- **Avoid stale servers.** A leftover uvicorn process can keep a port bound so new
  starts silently fail and you end up viewing old code. Always stop the previous
  server (`Ctrl+C`) or use `.\run.ps1`, which frees the port before starting. After a
  `git pull`, restart the server (or rely on `--reload`) so you serve current code.
- **Verify, don't assume.** Read the relevant file before changing it, and check your
  change works rather than guessing.

## Style

- Follow the conventions already in the file you're editing.
- Only add comments where they genuinely clarify intent.
- Keep functions small and readable — this is a learning codebase.

## Safety

- **Never put real customer data or PII** into code, prompts, commits, or test data.
- Don't commit secrets, tokens, or credentials.
