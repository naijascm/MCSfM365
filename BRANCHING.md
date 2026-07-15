# How we use branches

Every piece of work — labs and project features alike — lives on its **own branch**.
`main` is protected, so it always works for everyone: changes reach it only through a
**pull request** that another teammate **approves**.

## Naming convention

```
user/<alias>/<feature>
```

- **`<alias>`** — your account alias (for example `t-jsmith`).
- **`<feature>`** — a short description of the task, in lowercase with hyphens.
- **One task per branch.**

**Good examples**

```
user/t-jsmith/login-page
user/t-jsmith/ticket-timeline
```

Avoid names like `my-branch`, `firstname-branch`, or `test` — they don't say who owns the
branch or what it's for, and they're hard to find later.

## The everyday flow

You can do all of this from **VS Code's Source Control panel** (easiest) or from the
terminal — they do the same thing.

### In VS Code (the easy way)

1. Click the branch name in the **bottom-left status bar** → **Create new branch** →
   name it `user/<alias>/<feature>`.
2. Make your changes. Edited files appear in the **Source Control** panel.
3. Type a commit message → click **Commit**.
4. Click **Publish Branch** (first push) or **Sync Changes**.
5. Click **Create Pull Request** to open it against `main`.

### In the terminal (same steps)

```bash
# start a new branch off main
git checkout main
git pull
git checkout -b user/<alias>/<feature>

# ...make changes (with Copilot)...
git add .
git commit -m "Short description of what changed"

# share it, then open a pull request on GitHub
git push -u origin user/<alias>/<feature>
```

## Getting it merged

1. Open a **pull request** from your branch into `main`.
2. A teammate — **not the author** — reviews it: **Files changed → Review changes →
   Approve**.
3. Once it has **one approval**, click **Merge**. `main` stays protected and healthy.

> Use VS Code's Source Control panel for git; use the Copilot CLI for AI help.
