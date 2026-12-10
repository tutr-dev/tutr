---
title: Write lessons that teach
description: Understand lesson structure, learner calls, checks, explain-back, hints and quizzes, with practical authoring guidance.
---

Each lesson should teach one useful idea, let the learner try it, and say what evidence would show understanding.
The format makes the structure portable; the quality of the explanation is still the author's job.
This guide uses **Agent Courses 0.1**.

## The parts of a lesson

A lesson lives in its own folder with a `LESSON.md` file.
List it in the course's `## Lessons` section to put it in teaching order.
Start from the [generated scaffold](authoring.md), or a validated example rather than inventing frontmatter.

| Part | Purpose |
| --- | --- |
| Frontmatter | Declares the title, optional stage, calls, checks and objectives. |
| `## Goal` | States the learner-visible outcome before the tutor asks for readiness. |
| `## Build` | Gives teaching and practice material. |
| `## Hints` | Supplies ordered help rather than immediately giving away an answer. |
| `## Quiz` | Contains learner-facing practice questions and answer options. |
| `## Explain back` | Prompts the learner's own explanation. |
| `starter/` | Optional files copied into the editable project without replacing existing work. |
| `tutor/rubric.md` | Private criteria and threshold for explain-back. |
| `tutor/quiz.yaml` | Private quiz answers, reasons and optional reteaching guidance. |

Stages are `understand`, `practise`, `build` or `demonstrate`.
They describe the lesson; they do not award progress by themselves.
See the [Agent Courses specification](https://agentcourses.org) for the complete normative format.

## Start with a learner decision

This small introduction is adapted from the [reusable prompt course](../examples/reusable-prompt/choose/LESSON.md):

```markdown
---
title: Choose a task
stage: understand
calls:
  - id: choose-task
    ask: What task would you like a reusable prompt to help you with?
---

## Goal

Choose one task you repeat and would like help with.

## Build

Help the learner choose one task with a clear input and a useful answer.
Use a familiar example, then ask what would make the answer useful to them.
```

A call records a learner decision or reply.
The tutor must wait for the actual answer; its own suggestion cannot stand in for the learner's choice.

## Teach before testing

Explain why the idea helps, show a worked example, then ask for a small attempt.
Include a common mistake and a second way to explain the concept, so the tutor has useful material for reteaching.
Introduce unfamiliar words before using them in a question.
State required tools, accounts and prior knowledge in the course's compatibility notes and learner README.

Prefer a meaningful decision, prediction or explanation over an exercise that only asks someone to copy text.
For build work, the learner should make the substantive choices and produce the evidence the goal requires.
Keep mechanical help distinct from claiming that the tutor's work is the learner's.
During explain-back, do not let the tutor write or revise the assessed project for the learner.

## Check something observable

An observed check should identify the saved work to inspect and a clear condition for success.
This pattern is used by the [prompt-writing lesson](../examples/reusable-prompt/write/LESSON.md):

```yaml
checks:
  - id: prompt-has-parts
    kind: observe
    scope: [prompt.md]
    verify: prompt.md names one task, marks its changing input and describes a good answer.
objectives:
  - id: prompt-written
    text: You wrote a prompt for your chosen task that you can reuse.
    by: prompt-has-parts
```

Write `verify` as an observable condition, not “the learner understands this”.
Tie an objective's `by` to its actual check or `explain-back`.
Do not invent credit based on attendance or a tutor's reassurance.

Command checks need a host integration capable of permission-backed execution.
The current CLI can report observed checks but cannot execute command checks.
See the [command adapter](commands.md) before depending on that capability.

## Ask for explain-back

A demonstration can tie an objective to the learner's own explanation:

```yaml
title: Explain the prompt
stage: demonstrate
objectives:
  - id: prompt-explained
    text: You can explain how your prompt works when the input changes.
    by: explain-back
```

Add `## Goal`, `## Explain back` and a private `tutor/rubric.md`:

```markdown
---
pass: 2 of 3
---

- Names the changing input and where it belongs
- Connects one prompt instruction to the answer it shapes
- Explains a change they would make if the result stopped being useful
```

These are criterion statements, not a model answer to repeat.
The host's judgement must count the declared criteria, and its editing controls must cover the assessment.
See [assessment controls](sessions.md) for integration requirements and assurance limits.

## Add hints and quizzes

Write hints from a small nudge toward more specific help.
Do not make the first hint the finished solution.
Quiz questions belong in the lesson's authored review material; their private answer entries go in `tutor/quiz.yaml`.
An entry can include:

```yaml
- answer: 1
  why: The task stays the same, but the note being summarised changes.
  reteach: Imagine using this prompt with two notes. Which words describe the same job both times?
```

`answer` is the zero-based option index.
The corresponding lesson section uses numbered questions with list options:

```markdown
## Quiz

1. Which part changes when you reuse the prompt?
   - The task's purpose
   - The input note
```

Make wrong options reflect plausible misconceptions and explain why the correct answer works.
Optional `reteach` guidance should help the learner reason, not reveal the correct option.
Use [wrong-option feedback](authoring.md#address-a-specific-wrong-quiz-answer) to address a particular misconception.
Use the complete [quiz reteaching example](../examples/quiz-reteach/COURSE.md) for the matching learner-facing question format.

There is no fixed requirement for exactly three quiz questions in every lesson.
Quizzes are practice, not objective evidence. The CLI reteaches and retries a wrong current question before leaving review.

## Keep learner and tutor material separate

Do not put private rubric criteria or answer keys into learner-facing output wholesale.
Keep secrets out of the entire course, including tutor files: private teaching material is not a secure credential store.
Integrators must use the SDK's audience-specific views, not expose the unrestricted course definition.

Run strict validation and a real learner preview before [publishing a stable source](publishing.md).
