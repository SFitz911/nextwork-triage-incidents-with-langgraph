# Triage Incidents with LangGraph

> 📚 **NextWork learning project.** This is a practice project I built while working through NextWork's [Triage Incidents with LangGraph](https://nextwork.ai/projects/99102f24-d8e5-4201-add1-8b6e97e75030) guide. It is part of my **Learning** portfolio and is fully separate from my production projects.

**Category:** Learning › AI Solutions Engineering  
**Status:** ✅ Completed

**Proof:** Official NextWork write-up: [web](https://nextwork.ai/build_a_rag_api_with_fastapi_sfitz9111/docs/99102f24-d8e5-4201-add1-8b6e97e75030) · [PDF](proof/triage-incidents-with-langgraph.pdf)

## Overview

An alert fans out to three specialist agents at once using `Send`. Every step is checkpointed to SQLite, so if one specialist crashes, `resume` reruns only that one and keeps the others' findings. Each proposed fix belongs to a team, and the graph pauses at that team's `interrupt()` gate until it approves or rejects. When both teams have decided, a runbook is written.

## Summary

A LangGraph CLI routes INC-2041 to logs, deploys, and metrics specialists in parallel. In the live run, each specialist is a real model (local Ollama standing in for Gemini) and their completion order varies before the findings merge. A simulated crash resumes with only the failed specialist rerunning (SQLite checkpoints), and each owning team's approval gate pauses the flow until they decide. Then the runbook is published. The secret-mission status page shows every saved incident's findings, decisions, who it's waiting on, and the runbook, straight from the checkpoint and without advancing anything.

The checks behind this are in [`docs/verification.txt`](docs/verification.txt).

## Skills & tools

LangGraph, Multi-agent orchestration, Checkpointing (SQLite), Human-in-the-loop, Python

## What I built

- `triage.py`: the graph and CLI (`start`, `resume`, `approve`, `reject`, `status`).
- `incidents.json`: the fictional INC-2041 evidence.
- `demo.sh`: the full story (crash → resume → payments approves → checkout rejects → runbook).
- `test_triage.py`: crash/resume and approval-gate tests.
- `SPECIALIST_MODEL=qwen2.5:3b`: each specialist sends its evidence to a local model, which writes the summary and suspect as JSON. If the model fails, it falls back to the rule-based finding, and every finding records which one produced it.
- `status_page.py` (secret mission): a live, read-only web page (`http://127.0.0.1:8765/`, refreshes every 5 s) for every incident in the checkpoint DB. It uses `get_state` only, refuses POST, and the tests prove that rendering writes nothing to the checkpoint.
- `docs/llm-run.txt` and `docs/status-page.html`: a captured live run with model-written findings and the status page snapshot taken while waiting on both teams.

## How to run

```bash
pip install -r requirements.txt
bash demo.sh
```

```bash
SPECIALIST_MODEL=qwen2.5:3b python triage.py start INC-2041   # live-model specialists (Ollama on :11434)
python status_page.py                                           # secret mission: http://127.0.0.1:8765/
```

## Verification

I ran the verification command on 2026-12-02. The full output is in [`docs/verification.txt`](docs/verification.txt).

```bash
PYTHON=/workspace/nextwork-portfolio/.venv/bin/python bash demo.sh && /workspace/nextwork-portfolio/.venv/bin/python -m pytest -q -p no:cacheprovider test_triage.py
```

## Notes

**Model/provider substitution:** the guide's starter uses Gemini on Vertex AI in Cloud Shell, which needs a billed Google Cloud project. My specialists call a local open model (qwen2.5:3b through Ollama) with the same evidence. The 3B model gets logs and deploys right but reads the metrics as a checkout problem, missing the dependency-vs-capacity point, so the router reports the suspects it was given instead of claiming agreement. The default mode stays deterministic so CI and the tests don't need a model.

---

Original project: <https://nextwork.ai/projects/99102f24-d8e5-4201-add1-8b6e97e75030> · Part of my NextWork Learning portfolio ([hub](https://github.com/SFitz911/nextwork-portfolio)).
