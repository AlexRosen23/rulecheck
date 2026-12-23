"""Run every fixture case through one agent version and score it.

    python -m rulecheck.eval --version v1 --model llama3.2-cpu
    python -m rulecheck.eval --version v2 --model llama3.2-cpu
    python -m rulecheck.eval --version v3 --model llama3.2-cpu

Writes runs/<version>-<model>.jsonl (one line per case) and prints a summary.
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import sentry_sdk
from openai import OpenAI

from .agent import ROOT, as_dict, init_sentry, run_case
from .fixtures import CASES


def norm(v) -> str:
    return str(v or "").strip().lower()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--version", choices=["v1", "v2", "v3", "v4"], required=True)
    ap.add_argument("--model", default="llama3.2-cpu")
    ap.add_argument("--base-url", default="http://localhost:11434/v1")
    ap.add_argument("--cases", nargs="*", default=list(CASES))
    a = ap.parse_args()

    init_sentry(release=f"rulecheck@{a.version}")
    client = OpenAI(base_url=a.base_url, api_key="ollama")  # Ollama ignores the key
    out = ROOT / "runs" / f"{a.version}-{a.model.replace(':', '_')}.jsonl"
    out.parent.mkdir(exist_ok=True)

    rows = []
    with out.open("w") as fh:
        for cid in a.cases:
            rec = run_case(client, cid, a.version, a.model)
            d = as_dict(rec)
            truth = CASES[cid]["truth"]
            ans = rec.answer or {}
            d["truth"] = truth
            d["eligible_ok"] = norm(ans.get("eligible")) == truth["eligible"]
            d["cash_ok"] = norm(ans.get("top_prize_cash")) == truth["top_prize_cash"]
            d["finished_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
            fh.write(json.dumps(d) + "\n")
            rows.append(d)
            print(f"{cid:22} elig={norm(ans.get('eligible')) or '-':9} (truth {truth['eligible']:8}) "
                  f"cash={norm(ans.get('top_prize_cash')) or '-':8} tools={len(rec.tool_calls)} "
                  f"err={rec.tool_errors} tok={rec.input_tokens}/{rec.output_tokens} {rec.seconds}s", flush=True)

    n = len(rows)
    summary = {
        "version": a.version,
        "model": a.model,
        "cases": n,
        "eligible_correct": sum(r["eligible_ok"] for r in rows),
        "cash_correct": sum(r["cash_ok"] for r in rows),
        "parse_errors": sum(r["parse_error"] for r in rows),
        "tool_errors": sum(r["tool_errors"] for r in rows),
        "tool_calls": sum(len(r["tool_calls"]) for r in rows),
        "input_tokens": sum(r["input_tokens"] for r in rows),
        "output_tokens": sum(r["output_tokens"] for r in rows),
        "seconds": round(sum(r["seconds"] for r in rows), 1),
    }
    print(json.dumps(summary))
    (ROOT / "runs" / f"{a.version}-{a.model.replace(':', '_')}.summary.json").write_text(json.dumps(summary, indent=2))
    sentry_sdk.flush(timeout=10)


if __name__ == "__main__":
    main()
