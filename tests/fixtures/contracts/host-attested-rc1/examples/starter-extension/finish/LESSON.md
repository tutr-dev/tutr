---
title: Finish and explain
stage: demonstrate
checks:
- id: final-check
  script: final_check.py
  interpreter: python
  verify: agent.py defines an agent
  timeout: 30
  network: false
- id: agent-readable
  kind: observe
  verify: agent.py has readable names
  required: false
  scope:
  - agent.py
calls:
- id: choose-check
  ask: Which behaviour will the final check protect?
objectives:
- id: agent-passes
  text: The agent passes the final check
  by: final-check
- id: agent-explained
  text: The learner explains the agent
  by: explain-back
id: finish
---

## Goal

You can show the agent works and say why.

## Explain back

Explain which tool your agent calls and why you chose it.
