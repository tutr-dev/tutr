---
title: Preview, publish and update a course
description: Validate a course, test it in a clean learner workspace and share a stable Git source without changing existing learner pins.
---

A valid course still needs a learner preview before you share it.
Publish the exact source you tested, and treat existing learners' pinned versions as deliberate choices.

## Validate the source

```bash
tutr course validate ./my-course --strict
```

Read every finding's code, path and message.
Strict mode also refuses warnings; it does not execute checks or prove that the lesson teaches well.
Keep this command in your course repository's CI.

Make the course folder name match `name` in `COURSE.md`.
Include an outcome, licence, compatibility notes and stable lesson-folder IDs.
A learner README should say who the course is for, what they will make, prerequisites, the tested start command and where to get help.

## Preview outside the course checkout

Use a fresh learner workspace rather than mixing course source and session state:

```bash
mkdir my-course-preview
tutr course add ./my-course --workspace ./my-course-preview
tutr start my-course --workspace ./my-course-preview
```

Open the preview workspace in your agent host and ask it to teach the course.
If the course offers multiple project choices, follow the [explicit startup flow](cli.md#starting-a-course).
Use real learner answers; do not pre-confirm every gate to make a walkthrough pass.

Check that the tutor explains before testing, waits for answers, offers useful hints and revisits misconceptions.
Try a failed check, a wrong quiz answer, a revision, a skip and a stop/resume where the course supports them.
Inspect the resulting progress; skipped or tutor-authored work must not appear as earned learner evidence.
Make sure starter preparation never overwrites existing project work.

## Publish a stable Git source

Commit the course to a Git repository you are ready to share.
It can be the repository root or a subfolder.
At the root, the course's `name` must equal the repository name without `.git`.
In a subfolder, it must equal that folder's final segment.
Tag the reviewed commit, or use a full commit ID, and test that exact source in another clean workspace:

```bash
mkdir clean-preview
tutr course add 'gh:owner/repository@v1.0.0#courses/my-course' --workspace ./clean-preview
tutr start my-course --workspace ./clean-preview
```

Replace the placeholders with your repository, tag and course name.
Remove the `#courses/my-course` suffix for a root course.
Then publish that tested command in your README.
Do not advertise a branch name, browser `/tree/` URL or ZIP download as a supported pinned source.
See [source forms and authentication](course-sources.md) for private repositories and HTTPS alternatives.

## Plan updates around learner history

Keep the course name and lesson IDs stable when they still represent the same learning work.
Use meaningful version labels to explain changes to people, but do not assume semantic versioning decides upgrade safety.
Tutr compares captured content and compatibility; changed bytes can exist under the same version label.

Installing again does not replace the current snapshot.
Existing sessions move only through an [SDK upgrade preview and explicit learner acceptance](upgrades.md).
The CLI does not currently expose an upgrade command.

An accepted upgrade preserves the selected learner project and earlier history with its original attribution.
Current lesson position and evidence restart in a new generation.
Review the preview's findings and reset consequences with the learner before acceptance.

## Coming from Skilling

Tutr currently reads Agent Courses **0.1**.
Skilling's `course.yaml`, phase paths, homework mailbox and `skilling` commands are not interchangeable with this format.
Do not rename an old manifest and assume it has migrated.
Reauthor and validate the course, then test its teaching and evidence in a separate workspace.
Tutr does not impose Skilling's exactly-three-question quiz rule or automatic minor-version progress carry-over.

Authored feedback metadata is recognised, but this Tutr version collects or sends no course feedback.
See [feedback support](cli.md#course-feedback-is-not-supported).
