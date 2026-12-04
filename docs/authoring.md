---
title: Write your first course
description: Scaffold, edit and validate an Agent Courses 0.1 course with Tutr.
---

An Agent Course is a folder of Markdown files, not a hosted application.
Use Tutr to scaffold a valid starting point, then add goals, practice and evidence.

## Create a scaffold

With [the CLI installed](quickstart.md#use-the-cli-instead), run:

```bash
tutr course init ./my-course --title "My first course"
tutr course validate ./my-course --strict
```

The parent directory must exist, and `my-course` must be new or empty.
The command creates `COURSE.md`, `intro/LESSON.md` and a tutor rubric.

```text
my-course/
├── COURSE.md
└── intro/
    ├── LESSON.md
    └── tutor/
        └── rubric.md
```

## Describe the course

The frontmatter in `COURSE.md` declares the format and course metadata.
The course name must match its folder name.

```markdown
---
spec: "0.1"
name: my-course
description: Explain one useful idea in your own words.
version: 0.1.0
license: Apache-2.0
---

# My first course

## Outcome

Explain one useful idea and when you would use it.

## Lessons

1. [Explain the idea](intro/LESSON.md)
```

Keep the scaffold's lesson and rubric as your starting point.
Lesson IDs come from folder names, so renaming a folder changes its identity within the course.

## Give the tutor a style

Add optional Tutr metadata to the course frontmatter:

```yaml
metadata:
  tutr:
    tutor:
      persona: A patient coach who helps learners test their own ideas.
      tone: Warm, plainspoken and concise.
```

This guides the tutor's replies throughout the course.
It does not change the goals or relax assessment rules.

## Add an optional companion video

In the frontmatter of `COURSE.md` or a `LESSON.md`, add Tutr-specific metadata:

```yaml
metadata:
  tutr:
    videos:
      - url: https://video.example/choose-a-goal
        title: Choosing a goal
        start: "00:30"
        end: "02:15"
        transcript: tutor/choose-a-goal.txt
```

Each entry needs a title and an HTTPS URL with a host and no credentials.
Tutr checks the URL's syntax without contacting the video host.
Start and end are optional quoted `MM:SS` or `HH:MM:SS` timestamps.
If given, the end must be later than the start (or later than zero if the start is omitted).
An optional transcript path is relative to the Markdown file and must resolve to a UTF-8 text file inside the course.
Only tutor session views receive the transcript path and contents.
This does not make a file private elsewhere; keep lesson transcripts in the lesson's `tutor/` folder to protect them from public Markdown links.
Keep lesson Markdown self-contained: the video and transcript should not be required to complete any step.
This extension does not change the course's `spec: "0.1"` declaration.

## Add practice and evidence

Build lessons give the learner something to do.
Demonstrate lessons ask the learner to explain their understanding against a private rubric.
Checks can observe saved work or run through the host's command adapter.

Use the repository's examples instead of guessing the format:

- [Minimal course](../examples/minimal/COURSE.md): a goal, a short plan and explain-back.
- [Reusable prompt](../examples/reusable-prompt/COURSE.md): practise and explain a prompt you can reuse.
- [Quiz reteaching](../examples/quiz-reteach/COURSE.md): use a quiz to revisit a misconception.

[Write lessons that teach](lessons.md) explains lesson anatomy, calls, checks, objectives, private rubrics and useful reteaching.

Tutor rubrics and quiz keys are private teaching material.
Do not show an unrestricted course definition directly to learners.
Use audience-specific [session views](sessions.md) when building an integration.

### Address a specific wrong quiz answer

Each entry in `tutor/quiz.yaml` can include general `reteach` guidance and optional `feedback` for individual wrong options:

```yaml
- answer: 1
  why: The note changes, but the task stays the same.
  reteach: Compare the prompt with two different notes.
  feedback:
    0: Ask what would happen if you changed the instruction instead of the input.
```

Use zero-based integer positions for wrong options only, with non-empty text for each entry.
Tutr shows the matching text as `quiz-feedback` to the tutor, not to the learner.
If a wrong option has no feedback, the tutor can still use the lesson and any `reteach` guidance.

## Validate, then try it

```bash
tutr course validate ./my-course --strict
tutr course add ./my-course
tutr start my-course
```

Validation is local and read-only. It does not install a course or execute authored commands.
`--strict` also refuses warnings, so you can catch unknown optional fields before sharing the course.
Relative Markdown links must point to files, not folders. For example, link to a folder's `README.md`.
If you supply them, use an absolute URI for `metadata.homepage`, a BCP 47 tag for `metadata.language` and an SPDX identifier or a course file for `license`.

Tutr warns about narrow assessments and objectives a lesson can pass without proving:

| Warning | When it appears |
| --- | --- |
| `single-question-quiz` | A lesson's quiz has exactly one question. |
| `two-option-quiz` | Every question in a lesson's quiz has exactly two options. |
| `single-criterion-rubric` | An explain-back rubric scores exactly one criterion. |
| `objective-optional-check` | An objective's `by` names a check with `required: false`. The learner can pass the lesson without proving that objective. |

These warnings point to the lesson, except for `single-criterion-rubric`, which points to the rubric file.
These are valid Agent Courses 0.1 patterns outside strict validation.

After editing the source, an existing installation still uses its pinned snapshot.
Use an [explicit course upgrade](upgrades.md) to accept new content for an existing session.
Before sharing, [preview in a separate workspace and publish a stable Git source](publishing.md).
See the [Agent Courses specification](https://agentcourses.org) for the format and the [CLI reference](cli.md) for command options.
