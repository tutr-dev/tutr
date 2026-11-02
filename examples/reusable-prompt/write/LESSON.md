---
title: Write the prompt
stage: build
checks:
  - id: prompt-has-parts
    kind: observe
    scope: [prompt.md]
    verify: In the learner's own words, prompt.md names one task, marks where the changing input goes and describes what a good answer looks like.
objectives:
  - id: prompt-written
    text: You wrote a prompt for your chosen task that you can reuse.
    by: prompt-has-parts
---

## Goal

You have saved `prompt.md`, which names your task, marks where the changing input goes and describes a good answer.

## Build

This lesson adds `prompt.md` to the project, with a heading for each part. Help the learner fill in each part for the task they chose, in their own words. Do not write the prompt for them. When they say the file is saved, run the `prompt-has-parts` check, which reads the saved file.

## Hints

1. Start from the last time you did this task by hand. Write down what you asked for.
2. Put the part that changes each time in square brackets, such as `[paste the notes here]`.
3. Describe a good answer by its shape: its length, its sections or its tone.
