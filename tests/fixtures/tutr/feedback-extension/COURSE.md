---
spec: "0.1"
name: feedback-extension
description: Build a one-file agent and explain it. For beginners.
version: 1.0.0
license: Apache-2.0
project:
- own
metadata:
  tutr:
    feedback:
      destination: https://example.com/feedback
      ask: [rating, stuck, questions]
---

# Build a small agent

You'll build a small agent. Optional feedback asks about the next topic. A feedback declaration grants no consent.

## Outcome

`agent.py`: an agent that passes `final-check`.

## Lessons

1. [Meet the agent](intro/LESSON.md)
2. [Make the agent](make/LESSON.md)
3. [Finish and explain](finish/LESSON.md)
