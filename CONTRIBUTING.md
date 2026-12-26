# Contributing to Rulecheck

Thanks for helping. Rulecheck is small: a checker (`rulecheck/check.py`), the agent loop
(`rulecheck/agent.py`), an evaluation over fixed cases (`rulecheck/eval.py`, `rulecheck/fixtures.py`) and
unit tests (`tests/`).

## Set up

You need Python 3.12 and [`uv`](https://docs.astral.sh/uv/).

```bash
uv venv .venv --python 3.12
uv pip install --python .venv/bin/python -r requirements.txt
cp .env.example .env   # only needed to run the agent against a model
git config core.hooksPath .githooks
```

The hooks need [gitleaks](https://github.com/gitleaks/gitleaks) on your `PATH`.
Without it, commits and pushes are blocked on purpose.

## Test

```bash
scripts/test
```

This runs `pytest` in a throwaway environment built from the pinned `requirements.txt`. It needs no model, API
key or network at run time. Inside your own `.venv`, `.venv/bin/python -m pytest -q tests` runs the same tests.

The evaluation (`python -m rulecheck.eval`, `run_all.sh`) calls a real model and writes to `runs/`. It is not a
test. Run it only when you change the agent or the cases, and commit the new `runs/` files with the change that
caused them.

## Change something

1. Branch from `main` (`fix/…`, `feat/…`, `docs/…`).
2. Keep a change to one topic. If you change what the checker decides, add or update a case in `tests/`.
3. Run `scripts/test`.
4. Open a pull request. `main` changes only through pull requests: the pre-push hook refuses a direct push to
   `main` unless `ALLOW_MAIN_PUSH=1` is set for that one command (a deliberate exception, such as a reviewed
   release).

## Hooks

- `pre-commit`: gitleaks scans the staged changes. Findings are redacted. If a real secret was staged, remove it
  and rotate it. Never bypass the hook with `--no-verify`.
- `pre-push`: gitleaks scans every commit the remote does not have yet, and refuses direct pushes to `main`.

## Data and secrets

- Never commit `.env` or any key. `.env.example` lists the variable names only.
- Fixtures are short quoted excerpts of public contest pages. Keep them short, and add no personal data.
- Rulecheck helps you read; it is not legal advice (see the README's honesty notes).
