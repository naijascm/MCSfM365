# Copilot instructions

## Repository status

This repository is in an early/starter state. As of now it contains only static
files at the root:

- `hello.html` — a standalone static HTML page (heading + inline CSS, no build step).
- `readme.md` — placeholder content.

There is currently **no build system, package manifest, test suite, or linter**.
Do not assume tooling (npm, make, etc.) exists — verify before referencing it, and
add the corresponding config file when you introduce such tooling.

## Conventions

- Static HTML pages are self-contained: markup and styles live in the same file
  (inline `<style>`), with no external CSS/JS dependencies.
- Open HTML files directly in a browser to preview — there is no dev server.

## When adding new capabilities

When you introduce a build, test, or lint workflow (e.g. a `package.json`), update
this file with the exact commands to build, run a single test, and lint, so future
sessions can discover them without re-deriving the setup.
