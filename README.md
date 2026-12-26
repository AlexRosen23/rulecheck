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

Use `--provider ollama` for the local model and `--json` for machine-readable output. The exit code is 1 when the model returned no readable checklist. `pages/` holds the nine contests captured on 2026-12-23. Pages that were not captured are simply absent.

## Evaluate the agent

`rulecheck/fixtures.py` has nine contests with the answer a careful human reached for one entrant (a US adult, entering alone, not a student). `rulecheck/eval.py` runs an agent version over all of them and scores it:

```bash
./run_all.sh                     # all four versions, local model
.venv/bin/python -m rulecheck.eval --version v4 --model llama3.2-cpu
```

Results go to `runs/<version>-llama3.2-cpu.jsonl` and `.summary.json`.

| Version | What changed | Eligibility right | Cash prize right | Tool calls | Tokens in / out |
|---|---|---|---|---|---|
| v1 | reads overview + rules, model answers yes/no | 6/9 | 7/9 | 27 | 6,610 / 865 |
| v2 | + Register checklist tool, prompt says "a disagreement means conflict" | 7/9 | 7/9 | 35 | 8,338 / 999 |
| v3 | model judges each page separately, code combines the votes | 6/9 | 6/9 | 44 | 9,017 / 1,608 |
| v4 | model only copies the who-may-enter sentence from each page; code checks the quote is really on that page and applies the entrant rules | 8/9 | 6/9 | 35 | 8,477 / 1,542 |

Model: `llama3.2:3b` on CPU through Ollama, temperature 0. 0 tool errors and 0 parse errors in every run. Wall time ranged from 147 s (v4) to 1,262 s (v1) for all nine cases, but that isn't a fair speed comparison: v1-v3 ran while other heavy jobs shared the Mac, v4 ran in an exclusive slot.

What the traces showed:

- **v1** never saw the Register checklist, so it said "yes" on both Students-only contests.
- **v2** called the checklist tool and got back "Students only", then answered "yes" anyway, quoting the rules page's "Anyone over 13".
- **v3** made it worse: the 3B model read "Students only" and "ages 13-18" as "yes" for an adult, and gave verdicts for pages that were never captured.
- **v4** takes the judging away from the model. Both Students-only contests now come out `conflict`.

The one v4 miss (AWS partner hackathon) is visible in its trace: the model put the "AWS Partner employees" sentence under the rules page, which wasn't captured, so code marked it unverified, and the overview "quote" it gave was a line with no eligibility wording, which counted as "yes". Next fixes: look for a quote on every captured page, and treat a quote with no who-may-enter wording as `unknown`.

**Caveat:** v4's entrant rules (`_DISQUALIFIERS`, `_AGE_RANGE` in `rulecheck/agent.py`) were written after reading the v3 traces of these same nine cases, so 8/9 is not a held-out score.

## Tests

```bash
.venv/bin/python -m pytest -q tests
```

`scripts/test` runs the same tests in a throwaway environment built from the pinned `requirements.txt` (needs `uv`).

## Honesty notes

- Built with AI assistance (Claude Code). The fixtures are short excerpts of public contest pages, quoted for testing.
- Rulecheck helps you read; it is not legal advice. When it says `conflict`, ask the organizer before you register.
