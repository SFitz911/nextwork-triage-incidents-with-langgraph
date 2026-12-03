"""Multi-agent incident triage CLI (LangGraph).
- Router fans an alert out to three specialist agents IN PARALLEL (logs, deploys, metrics) with Send().
- Every step is checkpointed to SQLite: if a specialist crashes, `resume` reruns only the unfinished one.
- Proposed fixes are gated per owning team with interrupt(): the workflow pauses until each team decides.
- When all decisions are in, a runbook is published to runbooks/<inc>.md.
Usage: python triage.py start INC-2041 | resume INC-2041 | approve INC-2041 <team> | reject INC-2041 <team> | status INC-2041"""
import json, operator, os, pathlib, sqlite3, sys
from typing import Annotated, TypedDict
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, Send, interrupt

DATA = json.loads(pathlib.Path(__file__).with_name("incidents.json").read_text())
DB = os.environ.get("TRIAGE_DB", "triage.db")


class State(TypedDict):
    incident: str
    findings: Annotated[list, operator.add]
    fixes: list
    decisions: Annotated[list, operator.add]
    runbook: str


# ---- specialists: deterministic evidence analysis (an LLM can phrase the summary; set SUMMARY_MODEL) ----
def logs_agent(inc):
    lines = DATA[inc]["logs"]
    timeouts = [l for l in lines if "timeout" in l]
    return {"agent": "logs", "summary": f"{len(timeouts)} payment-client timeouts and a retry storm", "evidence": timeouts[:2], "suspect": "payments-gateway"}


def deploys_agent(inc):
    d = DATA[inc]["deploys"][0]
    return {"agent": "deploys", "summary": f"{d['service']} {d['version']} deployed at {d['at']}: {d['change']}", "evidence": [json.dumps(d)], "suspect": d["service"]}


def metrics_agent(inc):
    m = DATA[inc]["metrics"]
    jump = m["payments_p99_ms"][-1] / m["payments_p99_ms"][0]
    return {"agent": "metrics", "summary": f"payments p99 up {jump:.0f}x while checkout CPU is flat: dependency, not capacity", "evidence": [f"p99 {m['payments_p99_ms']}", f"cpu {m['cpu_checkout']}"], "suspect": "payments-gateway"}


RULES = {"logs": logs_agent, "deploys": deploys_agent, "metrics": metrics_agent}

# ---- optional LLM specialists: SPECIALIST_MODEL=qwen2.5:3b runs each specialist on a local Ollama model ----
# The model reads the same evidence and writes the summary + suspect. The guide uses Gemini on Vertex AI; this is
# the model/provider substitution. If the model errors or returns junk, the rule-based finding is used and marked.
OLLAMA = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")


def llm_agent(kind):
    def run(inc):
        import urllib.request
        base = RULES[kind](inc)
        evidence = {"logs": DATA[inc]["logs"], "deploys": DATA[inc]["deploys"], "metrics": DATA[inc]["metrics"]}[kind]
        prompt = (f"You are the {kind} specialist on an incident triage team. Incident {inc}: {DATA[inc]['title']}.\n"
                  f"Your evidence ({kind}):\n{json.dumps(evidence, indent=1)}\n\n"
                  "Reply with JSON only: {\"summary\": \"one sentence diagnosis citing the evidence\", "
                  "\"suspect\": \"the service most likely at fault\"}")
        body = json.dumps({"model": os.environ["SPECIALIST_MODEL"], "prompt": prompt, "stream": False, "format": "json",
                           "options": {"temperature": 0, "num_predict": 120}}).encode()
        try:
            req = urllib.request.Request(OLLAMA + "/api/generate", body, {"Content-Type": "application/json"})
            out = json.loads(json.load(urllib.request.urlopen(req, timeout=int(os.environ.get("LLM_TIMEOUT", "600"))))["response"])
            assert isinstance(out.get("summary"), str) and out["summary"].strip() and isinstance(out.get("suspect"), str)
            return dict(base, summary=out["summary"].strip(), suspect=out["suspect"].strip().lower(), by=os.environ["SPECIALIST_MODEL"])
        except Exception as e:  # never let a model failure break triage
            return dict(base, by=f"rules (model failed: {type(e).__name__})")
    return run


if os.environ.get("SPECIALIST_MODEL"):
    SPECIALISTS = {k: llm_agent(k) for k in RULES}
else:
    SPECIALISTS = {k: (lambda f: (lambda inc: dict(f(inc), by="rules")))(f) for k, f in RULES.items()}


def route(state):
    return [Send("specialist", {"incident": state["incident"], "kind": k}) for k in SPECIALISTS]


def specialist(task):
    kind = task["kind"]
    if os.environ.get("CRASH_AGENT") == kind:
        raise RuntimeError(f"{kind} specialist crashed (simulated)")
    f = SPECIALISTS[kind](task["incident"])
    print(f"  [{kind}] ({f['by']}) {f['summary']}")
    return {"findings": [f]}


def propose(state):
    suspects = {f["suspect"] for f in state["findings"]}
    fixes = [{"team": "payments", "action": "Roll back payments-gateway to v2.13.x (restore pool size 50)"},
             {"team": "checkout", "action": "Cap checkout retries at 2 with jitter to stop the retry storm"}]
    verdict = f"all specialists agree: {suspects.pop()}" if len(suspects) == 1 else f"specialists name: {', '.join(sorted(suspects))}; the deploy diff decides"
    print(f"  root cause ({verdict}); {len(fixes)} gated fixes proposed")
    return {"fixes": fixes}


def gate(team):
    def node(state):
        fix = next(f for f in state["fixes"] if f["team"] == team)
        decision = interrupt({"team": team, "action": fix["action"]})
        return {"decisions": [{"team": team, "action": fix["action"], "decision": decision}]}
    return node


def publish(state):
    inc = state["incident"]
    L = [f"# Runbook {inc}: {DATA[inc]['title']}\n", "## Findings"]
    L += [f"- **{f['agent']}** ({f.get('by', 'rules')}): {f['summary']}" for f in sorted(state["findings"], key=lambda f: f["agent"])]
    L += ["", "## Gated fixes"]
    L += [f"- [{d['decision'].upper()}] ({d['team']}) {d['action']}" for d in state["decisions"]]
    text = "\n".join(L) + "\n"
    pathlib.Path("runbooks").mkdir(exist_ok=True)
    pathlib.Path(f"runbooks/{inc.lower()}.md").write_text(text)
    print(f"  runbook published: runbooks/{inc.lower()}.md")
    return {"runbook": text}


def build():
    g = StateGraph(State)
    g.add_node("specialist", specialist)
    g.add_node("propose", propose)
    for t in ("payments", "checkout"):
        g.add_node(f"gate_{t}", gate(t))
    g.add_node("publish", publish)
    g.add_conditional_edges(START, route, ["specialist"])
    g.add_edge("specialist", "propose")
    g.add_edge("propose", "gate_payments"); g.add_edge("propose", "gate_checkout")   # both teams decide independently
    g.add_edge(["gate_payments", "gate_checkout"], "publish")
    g.add_edge("publish", END)
    return g.compile(checkpointer=SqliteSaver(sqlite3.connect(DB, check_same_thread=False)))


def show(app, cfg):
    st = app.get_state(cfg)
    waiting = [i.value for t in st.tasks for i in t.interrupts]
    done = sorted(f["agent"] for f in st.values.get("findings", []))
    print(f"  findings from: {done}; waiting on: {[w['team'] for w in waiting] or 'nothing'}; next: {st.next}")
    return waiting


def main(cmd, inc, team=None):
    app, cfg = build(), {"configurable": {"thread_id": inc}}
    try:
        if cmd == "start":
            app.invoke({"incident": inc, "findings": [], "fixes": [], "decisions": [], "runbook": ""}, cfg)
        elif cmd == "resume":
            app.invoke(None, cfg)
        elif cmd in ("approve", "reject"):
            st = app.get_state(cfg)
            target = next(i for t in st.tasks for i in t.interrupts if i.value["team"] == team)
            app.invoke(Command(resume={target.id: "approved" if cmd == "approve" else "rejected"}), cfg)
    except RuntimeError as e:
        print(f"  !! {e}. Completed work is checkpointed; run `resume`.")
    show(app, cfg)


if __name__ == "__main__":
    main(*sys.argv[1:])
