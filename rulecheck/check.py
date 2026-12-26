"""Rulecheck CLI: check any contest's pages before you tick "I agree".

    python -m rulecheck.check --name "MACHINE AGE" \
        --page overview=pages/machine-age/overview.txt \
        --page rules=pages/machine-age/rules.txt \
        --page registration=pages/machine-age/registration.txt \
        --page prizes=pages/machine-age/prizes.txt \
        --profile profile.example.json --provider nebius

The model reads each page through a tool (so every read is a traced tool call), then fills a
fixed checklist. Every quote it gives as evidence is checked against the page text; quotes that
are not in the page are marked UNVERIFIED instead of being trusted.

Providers (OpenAI-compatible):
  nebius  https://api.tokenfactory.nebius.com/v1/   key from NEBIUS_API_KEY
  ollama  http://localhost:11434/v1                  local open-weight model, no key
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path

import sentry_sdk
from openai import OpenAI

from .agent import init_sentry

PROVIDERS = {
    "nebius": {"base_url": "https://api.tokenfactory.nebius.com/v1/", "key_env": "NEBIUS_API_KEY",
               "default_model": "meta-llama/Llama-3.3-70B-Instruct"},
    "ollama": {"base_url": "http://localhost:11434/v1", "key_env": None, "default_model": "llama3.2-cpu"},
}

FIELDS = {
    "eligible": "yes | no | conflict  (may THIS entrant enter? conflict = two sources disagree)",
    "top_prize_cash": "yes | no | unknown  (is the top prize paid in cash, not credits or goods?)",
    "ai_tools_allowed": "yes | no | unstated  (may entrants use AI coding/writing tools?)",
    "new_work_only": "yes | no | unstated  (must the project be created during the contest?)",
    "public_repo_required": "yes | no | unstated",
    "video_required": "yes | no | unstated",
    "deadline": "the submission deadline as written, or unstated",
}

SYSTEM = (
    "You check a contest's pages for one entrant before they register. Read EVERY page with the read_page tool "
    "(call it once per page name you are given). The registration checklist is what the entrant must sign, so it "
    "counts as much as the rules. If two pages disagree about who may enter, eligible is \"conflict\". "
    "Then reply with ONLY one JSON object with these keys:\n"
    + "\n".join(f'  "{k}": {v}' for k, v in FIELDS.items())
    + '\n  "evidence": {<key>: "<exact short quote copied from a page>"} for each key you answered\n'
    '  "questions_for_organizer": [<questions the entrant should ask before ticking any box>]\n'
    "Quote exactly; do not paraphrase inside evidence."
)


def read_tool_schema(page_names: list[str]) -> list[dict]:
    return [{
        "type": "function",
        "function": {
            "name": "read_page",
            "description": "Read one page of the contest by name.",
            "parameters": {
                "type": "object",
                "properties": {"page": {"type": "string", "enum": page_names}},
                "required": ["page"],
            },
        },
    }]


_TYPOGRAPHY = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u2013": "-", "\u2014": "-"})


def norm_ws(s: str) -> str:
    """Lower case, single spaces, straight quotes and dashes: models often retype a page's curly ones."""
    return re.sub(r"\s+", " ", (s or "").translate(_TYPOGRAPHY)).strip().lower()


def evidence_of(answer: dict | None) -> dict[str, str]:
    """The model's quotes by checklist key. Models sometimes send a list or a bare string: that is no evidence."""
    ev = (answer or {}).get("evidence")
    return {k: str(q) for k, q in ev.items() if q} if isinstance(ev, dict) else {}


def verify_quotes(evidence: dict, pages: dict[str, str]) -> dict[str, bool]:
    """True when the quote stands, as whole words, on one page. A quote with no words in it is never verified."""
    texts = [norm_ws(t) for t in pages.values()]

    def found(q) -> bool:
        quote = norm_ws(str(q or "")).strip("\"' ")
        if not re.search(r"\w", quote):
            return False
        return any(re.search(rf"(?<!\w){re.escape(quote)}(?!\w)", t) for t in texts)

    return {k: found(q) for k, q in (evidence or {}).items()}


def run_check(client: OpenAI, model: str, name: str, pages: dict[str, str], profile: str,
              max_steps: int = 8) -> dict:
    page_names = list(pages)
    max_steps = max(max_steps, len(page_names) + 2)  # many models read one page per step, then need one to answer
    user = (f"Contest: {name}. Entrant: {profile}. Pages available: {', '.join(page_names)}. "
            "Read them all, then answer.")
    messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]
    stats = {"model_calls": 0, "tool_calls": 0, "tool_errors": 0, "input_tokens": 0, "output_tokens": 0,
             "pages_read": []}
    t0 = time.perf_counter()
    final = ""
    with sentry_sdk.start_span(
        name="invoke_agent Rulecheck",
        attributes={"sentry.op": "gen_ai.invoke_agent", "gen_ai.operation.name": "invoke_agent",
                    "gen_ai.agent.name": "Rulecheck", "gen_ai.request.model": model,
                    "gen_ai.system_instructions": SYSTEM, "rulecheck.contest": name},
    ) as agent_span:
        for _ in range(max_steps):
            resp = client.chat.completions.create(model=model, messages=messages,
                                                  tools=read_tool_schema(page_names), temperature=0)
            stats["model_calls"] += 1
            if resp.usage:
                stats["input_tokens"] += resp.usage.prompt_tokens or 0
                stats["output_tokens"] += resp.usage.completion_tokens or 0
            msg = resp.choices[0].message
            if not msg.tool_calls:
                final = msg.content or ""
                break
            messages.append({"role": "assistant", "content": msg.content or "", "tool_calls": [
                {"id": tc.id, "type": "function",
                 "function": {"name": tc.function.name, "arguments": tc.function.arguments}}
                for tc in msg.tool_calls]})
            for tc in msg.tool_calls:
                stats["tool_calls"] += 1
                with sentry_sdk.start_span(
                    name="execute_tool read_page",
                    attributes={"sentry.op": "gen_ai.execute_tool", "gen_ai.operation.name": "execute_tool",
                                "gen_ai.agent.name": "Rulecheck", "gen_ai.tool.name": "read_page",
                                "gen_ai.tool.call.arguments": tc.function.arguments or ""},
                ) as span:
                    try:
                        page = json.loads(tc.function.arguments or "{}").get("page")
                        if page not in pages:
                            raise KeyError(f"no page {page!r}; pages: {', '.join(page_names)}")
                        result = pages[page]
                        stats["pages_read"].append(page)
                    except Exception as exc:
                        span.status = "error"
                        span.set_attribute("error.type", type(exc).__name__)
                        stats["tool_errors"] += 1
                        result = f"ERROR: {exc}"
                    span.set_attribute("gen_ai.tool.call.result", result[:2000])
                messages.append({"role": "tool", "tool_call_id": tc.id, "content": result})

        m = re.search(r"\{.*\}", final, re.S)
        answer = None
        if m:
            try:
                answer = json.loads(m.group(0))
            except json.JSONDecodeError:
                answer = None
        unread = [p for p in page_names if p not in stats["pages_read"]]
        verified = verify_quotes(evidence_of(answer), pages)
        stats["seconds"] = round(time.perf_counter() - t0, 2)
        agent_span.set_attributes({
            "gen_ai.usage.input_tokens": stats["input_tokens"],
            "gen_ai.usage.output_tokens": stats["output_tokens"],
            "rulecheck.unread_pages": ",".join(unread),
            "rulecheck.unverified_quotes": sum(1 for ok in verified.values() if not ok),
            "rulecheck.parse_error": answer is None,
        })
        if answer is None or unread:
            agent_span.status = "error"
    return {"contest": name, "model": model, "answer": answer, "raw": final if answer is None else "",
            "unread_pages": unread, "quote_verified": verified, "stats": stats}


def to_markdown(r: dict) -> str:
    a = r["answer"] or {}
    ev = evidence_of(a)

    def cell(v) -> str:
        return re.sub(r"\s+", " ", str(v)).replace("|", "/")

    lines = [f"# Rulecheck: {r['contest']}", "", f"Model: `{r['model']}`", ""]
    if r["answer"] is None:
        lines += ["**The model did not return a readable checklist.** Raw reply:", "", "```", r["raw"][:2000], "```"]
        return "\n".join(lines)
    if r["unread_pages"]:
        lines += [f"> Warning: the model never opened: {', '.join(r['unread_pages'])}. Treat answers as incomplete.", ""]
    lines += ["| Check | Answer | Evidence |", "|---|---|---|"]
    for k in FIELDS:
        q = ev.get(k, "")
        tag = "" if not q else (" (verified)" if r["quote_verified"].get(k) else " **(UNVERIFIED: not in the pages)**")
        lines.append(f"| {k} | {cell(a.get(k, '-'))} | {cell(q)}{tag} |")
    qs = a.get("questions_for_organizer") or []
    qs = [qs] if isinstance(qs, str) else qs
    if qs:
        lines += ["", "## Ask the organizer before you tick any box", *[f"- {q}" for q in qs]]
    s = r["stats"]
    lines += ["", f"_{s['model_calls']} model calls, {s['tool_calls']} page reads, "
                  f"{s['input_tokens']}/{s['output_tokens']} tokens in/out, {s['seconds']} s._"]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--name", required=True)
    ap.add_argument("--page", action="append", required=True, metavar="NAME=FILE")
    ap.add_argument("--profile", help="JSON file with an 'entrant' sentence", default=None)
    ap.add_argument("--provider", choices=list(PROVIDERS), default="nebius")
    ap.add_argument("--model", default=None)
    ap.add_argument("--json", action="store_true", help="print JSON instead of Markdown")
    a = ap.parse_args(argv)

    pages = {}
    for item in a.page:
        n, _, f = item.partition("=")
        pages[n.strip()] = Path(f).read_text()
    profile = "a US adult entering alone, not a student"
    if a.profile:
        profile = json.loads(Path(a.profile).read_text())["entrant"]

    prov = PROVIDERS[a.provider]
    init_sentry(release="rulecheck@check")
    key = os.environ.get(prov["key_env"]) if prov["key_env"] else "ollama"
    if not key:
        print(f"Set {prov['key_env']} first (see README).", file=sys.stderr)
        return 2
    client = OpenAI(base_url=prov["base_url"], api_key=key)
    r = run_check(client, a.model or prov["default_model"], a.name, pages, profile)
    print(json.dumps(r, indent=2) if a.json else to_markdown(r))
    sentry_sdk.flush(timeout=10)
    return 0 if r["answer"] is not None else 1


if __name__ == "__main__":
    raise SystemExit(main())
