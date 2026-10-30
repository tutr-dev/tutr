---
title: Make the agent
stage: build
checks:
- id: agent-runs
  kind: observe
  verify: agent.py exists and defines an agent
  scope:
  - agent.py
objectives:
- id: agent-runs-ok
  text: The agent runs
  by: agent-runs
id: make
---

## Goal

Your agent runs.

## Build

Ask the learner how to start the agent, then create `agent.py` with them.

Use the [local plan](assets/plan.md) and the [shared tool notes](../../assets/tool-notes.md).
