# Rulecheck

Check a contest's pages before you tick "I agree".

On Devpost and similar sites, who may enter is written in three places that don't always agree: the landing page, the official rules, and the checklist on the Register form that you have to tick. On 2026-12-23 two open hackathons said "Everyone" or "Anyone over 13" on their pages while the Register checklist said **Students only**. Ticking that box as a non-student would be a false statement.

Rulecheck reads every page with a tool call, fills a fixed checklist (eligible, cash or credits, AI tools allowed, new work only, public repo, video, deadline) and checks that every quote it gives as evidence really appears in the pages. A quote that isn't there is marked **UNVERIFIED**, not trusted.

It runs on any OpenAI-compatible endpoint:

| Provider | Base URL | Key |
|---|---|---|
| `nebius` (default) | `https://api.tokenfactory.nebius.com/v1/` | `NEBIUS_API_KEY` |
| `ollama` | `http://localhost:11434/v1` | none (local open-weight model) |

Every run is traced with Sentry Agent Tracing when `SENTRY_DSN` is set: one `gen_ai.invoke_agent` span per check, a `gen_ai.chat` span per model call (from the Sentry OpenAI integration) and a `gen_ai.execute_tool` span per page read.

## Setup

```bash
uv venv .venv --python 3.12
uv pip install --python .venv/bin/python -r requirements.txt
cp .env.example .env   # then fill in the values you have
```

`.env` keys: `NEBIUS_API_KEY` (Nebius Token Factory), `SENTRY_DSN` (optional, turns on tracing).

For a local model instead of Nebius:

```bash
ollama pull llama3.2:3b
ollama create llama3.2-cpu -f Modelfile.llama3.2-cpu   # CPU-only variant, temperature 0
```

## Check a contest

Save each page as a text file (copy the landing page, the rules' eligibility section, the Register form's eligibility checklist and the prize list), then:

```bash
.venv/bin/python -m rulecheck.check --name "MACHINE AGE" \
  --page overview=pages/machine-age/overview.txt \
  --page rules=pages/machine-age/rules.txt \
  --page registration=pages/machine-age/registration.txt \
  --page prizes=pages/machine-age/prizes.txt \
  --profile profile.example.json --provider nebius
```

Use `--provider ollama` for the local model and `--json` for machine-readable output. `pages/` holds the nine contests captured on 2026-12-23. Pages that were not captured are simply absent.

## Evaluate the agent

`rulecheck/fixtures.py` has nine contests with the answer a careful human reached for one entrant (a US adult, entering alone, not a student). `rulecheck/eval.py` runs an agent version over all of them and scores it:

```bash
./run_all.sh          # v1 (overview + rules) and v2 (+ registration checklist), local model
```

Results go to `runs/*.jsonl` and `runs/*.summary.json`.

## Tests

```bash
.venv/bin/python -m pytest -q tests
```

## Honesty notes

- Built with AI assistance (Claude Code). The fixtures are short excerpts of public contest pages, quoted for testing.
- Rulecheck helps you read; it is not legal advice. When it says `conflict`, ask the organizer before you register.
