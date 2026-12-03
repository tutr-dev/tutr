---
title: How Tutr works
description: Understand courses, sessions, evidence and the boundary between Tutr and your agent host.
---

Tutr supplies the structure of a tutoring session. Your agent supplies the conversation.
The course sets the goals and evidence; the learner does the work.

## Courses are Markdown folders

An Agent Courses 0.1 course has a `COURSE.md` file and lesson folders containing `LESSON.md` files.
It can include starter files, observations, command checks, quizzes and private tutor rubrics.
Courses can live in a local folder or a Git repository.

Tutr validates the course and retains a pinned snapshot when you install it.
The pin identifies the captured content, not the author's identity or the course's safety.

## Sessions remember what happened

A session records the current lesson, legal next actions and committed evidence.
Reading a session does not advance it.
Restarting the host resumes committed history rather than beginning again.

The SDK uses a revision and request key for each change.
These prevent stale actions and make retries safe.
See [the session SDK](sessions.md) for the integration contract.

## Evidence is not attendance

A passed required check or explain-back can support lesson completion.
Objective credit also depends on the authored evidence and learner attribution.
Skipped lessons remain skipped, and hints or quiz answers alone do not earn objective credit.

The learner chooses when to start, when to enter explain-back and when to leave it.
The host must wait for an actual learner reply before reporting confirmation.

## Tutr and the host have different jobs

| Tutr | Your agent host |
| --- | --- |
| Validates and pins courses | Presents the conversation to the learner |
| Tracks legal teaching actions | Relays real learner replies and consent |
| Records reported evidence | Runs permitted checks and reports outcomes |
| Keeps durable progress and upgrade history | Enforces editing controls during explain-back |

The supported context is **host-attested**: Tutr assumes the host's reports are honest.
Bindings stop stale or inconsistent reports, but do not authenticate a human or create a security sandbox.
Host qualification and protected teaching authority are not provided.

Course material can include commands. Installing a course is not permission to run them.
The [command adapter](commands.md) uses the host's permission and execution services.

## Upgrades are explicit

Course snapshots do not change underneath a session.
An [upgrade preview](upgrades.md) shows the proposed version and its effect on progress.
Acceptance needs learner confirmation and retains the original attribution of earlier work.
Learner project files are not replaced by accepting an upgrade.
