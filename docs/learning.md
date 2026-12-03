---
title: While you learn
description: Resume a course, understand lesson gates, inspect progress and look after your learning workspace.
---

Your learning folder keeps the course and its progress between conversations.
The tutor should work from that saved record, not guess what you finished from chat history.

## A lesson is a conversation

The tutor introduces the authored goal and waits for you to say you are ready.
It teaches the idea before asking you to practise it or answer a quiz.
You can ask for another example, a slower explanation or a hint.
You can ask for help at the goal before agreeing to begin; a hint does not advance the lesson.

Checks inspect work you have saved, or use a command through a capable host.
An explain-back asks you to explain the idea in your own words against the course's rubric.
The tutor must ask before entering or leaving explain-back; editing is paused during that assessment.
If your explanation needs more work, the tutor asks one focused follow-up about an idea you missed.
Then give your whole revised explanation, not just an answer to the follow-up.
You can choose to revise or skip instead of passing. A skip stays recorded as a skip.

Quizzes help you practise, but quiz answers alone never pass a lesson or earn objective credit.
In the current CLI, a wrong answer keeps that question open while the tutor reteaches the idea.
See [how evidence works](concepts.md#evidence-is-not-attendance).

## Stop and resume

Close the host when you need to stop.
Open the **same learning folder** later and ask the agent to resume the installed course.
You do not need to install it again.

From that folder, the CLI can inspect the saved position:

```bash
tutr list
tutr resume reusable-prompt
tutr progress reusable-prompt
```

Replace `reusable-prompt` with the installed name shown by `tutr list`.
Reading progress does not advance a lesson.
The CLI exposes tutor-facing content on agent commands; let the agent present it rather than displaying raw JSON to learners.

## Understand your progress

`tutr progress COURSE` reports passed, skipped and remaining lessons, objectives, streaks and badges.
A lesson can be finished without earning every objective if the evidence or attribution is insufficient.
A hint, chat message or successful installation is not proof of learning.

Streaks use the machine's local calendar by default.
To inspect another timezone:

```bash
tutr progress reusable-prompt --timezone Europe/London
```

See the [badge rules](sessions.md#earned-badges) for the milestones and what counts toward them.

## Keep the right folder

| Part | What it contains |
| --- | --- |
| Your selected project | The notes, code and other work you create. |
| `.agents/courses.lock` | Installed course names, identities and source pins. |
| `.agents/course-snapshots/` | Retained course content, separate from its author's checkout. |
| `.agents/course-installations/` | Local metadata for retained installations and their Tutr profiles. |
| `.agents/records/` | Local session history and related state. |
| `.agents/courses/` | Portable progress projections derived from session history. |

These are local files, not a cloud account or automatic backup.
Keep the workspace, hidden files and learner project together when backing up.
To move your learning, move or copy that whole folder with its hidden files, keep its internal layout and reopen it at the new location.
Do not edit hidden state to award yourself progress or repair a refusal.
Keep private course content and learner records out of public repositories unless you intend to share them.

The workspace defaults to the current directory; Tutr does not search parent folders automatically.
From another directory, pass `--workspace /path/to/learning` on commands that accept it.
For example:

```bash
tutr progress reusable-prompt --workspace /path/to/learning
```

## Add another course or update one

Use the same workspace to [install another course](course-sources.md), then start it by its reported name.
Installing an existing course again does not update its pin.
Course content changes only through an [explicit upgrade](upgrades.md); the CLI does not currently expose that SDK operation.
Upgrades preserve your project files but can restart progress in a new generation, so read the preview before accepting.

The CLI can read a retained local course without fetching it again.
Your cloud agent still needs its usual account and network access.

## A few useful words

| Word | Meaning |
| --- | --- |
| Course | A validated `COURSE.md` folder with an ordered set of lessons. |
| Workspace | The folder holding your installations and session state. |
| Project | The editable files used for your learning work. |
| Pin | The exact captured course content used by an installation. |
| Check | Authored evidence from saved work or a permitted command. |
| Explain-back | Your own explanation judged against the lesson's private rubric. |

If setup, fetching or recovery fails, use [troubleshooting](troubleshooting.md).
