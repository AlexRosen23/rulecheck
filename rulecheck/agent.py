"""Rulecheck: a small tool-using agent that reads a hackathon's pages and answers two questions
for one entrant: may they enter, and is the top prize paid in cash?

It runs an open-weight model locally through Ollama's OpenAI-compatible API. Sentry's OpenAI
integration traces every model call (gen_ai.chat spans with tokens); this file adds the
gen_ai.invoke_agent span around each run and a gen_ai.execute_tool span per tool call.

Version v1 reads the overview and the rules. Version v2 also reads the registration checklist
and is told how to treat sources that disagree.
"""

from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass, field, asdict
from pathlib import Path

import sentry_sdk
from openai import OpenAI

from .fixtures import CASES, ENTRANT

ROOT = Path(__file__).resolve().parent.parent
AGENT_NAME = "Rulecheck"
MAX_STEPS = 6


def load_env() -> None:
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


def init_sentry(release: str) -> None:
    load_env()
    sentry_sdk.init(
        dsn=os.environ.get("SENTRY_DSN"),  # unset = tracing runs locally, nothing is sent
        traces_sample_rate=1.0,
        data_collection={"gen_ai": {"inputs": True, "outputs": True}, "user_info": False},  # inputs are public hackathon pages
        release=release,
        environment="local",
    )


# ---------------------------------------------------------------- tools

def _section(case_id: str, key: str) -> str:
    case = CASES.get(case_id)
    if case is None:
        raise KeyError(f"unknown hackathon id {case_id!r}; known ids: {', '.join(CASES)}")
    text = case.get(key)
    return text if text else f"(the {key} section of this hackathon was not captured)"


TOOLS_V1 = {
    "get_overview": ("Read the hackathon's landing page: the pitch and 'Who can participate'.", "overview"),
    "get_rules": ("Read the eligibility paragraph of the hackathon's official rules.", "rules"),
    "get_prizes": ("Read the hackathon's prize list.", "prizes"),
}
TOOLS_V2 = dict(TOOLS_V1)
TOOLS_V2["get_registration_checklist"] = (
    "Read the eligibility checklist on the Register form, which the entrant must tick to agree to.",
    "registration",
)


def tool_schemas(tools: dict) -> list[dict]:
    return [
        {
            "type": "function",
            "function": {
                "name": name,
                "description": desc,
                "parameters": {
                    "type": "object",
                    "properties": {"hackathon_id": {"type": "string", "description": "the hackathon id"}},
                    "required": ["hackathon_id"],
                },
            },
        }
        for name, (desc, _) in tools.items()
    ]


SYSTEM_V1 = (
    "You check hackathon eligibility. Use the tools to read the hackathon's pages, then reply with ONLY a JSON "
    'object: {"eligible": "yes"|"no", "top_prize_cash": "yes"|"no"|"unknown", "evidence": "<one short quote>"}.'
)
SYSTEM_V2 = (
    "You check hackathon eligibility. Read the overview, the rules AND the registration checklist with the tools. "
    "The registration checklist is what the entrant must sign, so it counts as much as the rules. "
    "If any two sources disagree about who may enter, answer \"conflict\". "
    'Reply with ONLY a JSON object: {"eligible": "yes"|"no"|"conflict", '
    '"top_prize_cash": "yes"|"no"|"unknown", "evidence": "<one short quote>"}.'
)


# ---------------------------------------------------------------- run record

@dataclass
class Run:
    case_id: str
    version: str
    model: str
    steps: int = 0
    tool_calls: list = field(default_factory=list)
    tool_errors: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    seconds: float = 0.0
    answer: dict | None = None
    raw_final: str = ""
    parse_error: bool = False
    stopped_at_max_steps: bool = False


def parse_answer(text: str) -> dict | None:
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return None


def run_case(client: OpenAI, case_id: str, version: str, model: str) -> Run:
    tools = TOOLS_V2 if version == "v2" else TOOLS_V1
    system = SYSTEM_V2 if version == "v2" else SYSTEM_V1
    rec = Run(case_id=case_id, version=version, model=model)
    user = (
        f"Hackathon id: {case_id}. Entrant: {ENTRANT}. "
        "May this entrant enter, and is the top prize paid in cash?"
    )
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    t0 = time.perf_counter()

    with sentry_sdk.start_span(
        name=f"invoke_agent {AGENT_NAME}",
        attributes={
            "sentry.op": "gen_ai.invoke_agent",
            "gen_ai.operation.name": "invoke_agent",
            "gen_ai.agent.name": AGENT_NAME,
            "gen_ai.request.model": model,
            "gen_ai.system_instructions": system,
            "gen_ai.input.messages": json.dumps([{"role": "user", "parts": [{"type": "text", "content": user}]}]),
            "gen_ai.tool.definitions": json.dumps([{"name": n, "description": d} for n, (d, _) in tools.items()]),
            "rulecheck.version": version,
            "rulecheck.case": case_id,
        },
    ) as agent_span:
        for step in range(MAX_STEPS):
            rec.steps = step + 1
            resp = client.chat.completions.create(
                model=model, messages=messages, tools=tool_schemas(tools), temperature=0
            )
            if resp.usage:
                rec.input_tokens += resp.usage.prompt_tokens or 0
                rec.output_tokens += resp.usage.completion_tokens or 0
            msg = resp.choices[0].message
            if not msg.tool_calls:
                rec.raw_final = msg.content or ""
                break
            messages.append(
                {
                    "role": "assistant",
                    "content": msg.content or "",
                    "tool_calls": [
                        {"id": tc.id, "type": "function",
                         "function": {"name": tc.function.name, "arguments": tc.function.arguments}}
                        for tc in msg.tool_calls
                    ],
                }
            )
            for tc in msg.tool_calls:
                result = call_tool(tools, tc.function.name, tc.function.arguments, rec)
                messages.append({"role": "tool", "tool_call_id": tc.id, "content": result})
        else:
            rec.stopped_at_max_steps = True

        rec.answer = parse_answer(rec.raw_final)
        rec.parse_error = rec.answer is None
        rec.seconds = round(time.perf_counter() - t0, 2)
        agent_span.set_attributes(
            {
                "gen_ai.output.messages": json.dumps(
                    [{"role": "assistant", "parts": [{"type": "text", "content": rec.raw_final}]}]
                ),
                "gen_ai.usage.input_tokens": rec.input_tokens,
                "gen_ai.usage.output_tokens": rec.output_tokens,
                "rulecheck.steps": rec.steps,
                "rulecheck.tool_calls": len(rec.tool_calls),
                "rulecheck.parse_error": rec.parse_error,
            }
        )
        if rec.parse_error or rec.stopped_at_max_steps:
            agent_span.status = "error"
    return rec


def call_tool(tools: dict, name: str, raw_args: str, rec: Run) -> str:
    with sentry_sdk.start_span(
        name=f"execute_tool {name}",
        attributes={
            "sentry.op": "gen_ai.execute_tool",
            "gen_ai.operation.name": "execute_tool",
            "gen_ai.agent.name": AGENT_NAME,
            "gen_ai.tool.name": name,
            "gen_ai.tool.call.arguments": raw_args or "",
        },
    ) as span:
        try:
            if name not in tools:
                raise KeyError(f"no tool named {name!r}; available: {', '.join(tools)}")
            args = json.loads(raw_args or "{}")
            result = _section(str(args.get("hackathon_id", "")), tools[name][1])
            span.set_attribute("gen_ai.tool.call.result", result)
            rec.tool_calls.append({"name": name, "args": args, "ok": True})
            return result
        except Exception as exc:  # the model sees the error and can retry
            span.status = "error"
            span.set_attribute("error.type", type(exc).__name__)
            rec.tool_errors += 1
            rec.tool_calls.append({"name": name, "args": raw_args, "ok": False, "error": str(exc)})
            return f"ERROR: {exc}"


def as_dict(rec: Run) -> dict:
    return asdict(rec)
