---
title: Course validation codes
description: Find Tutr validation codes and their Agent Courses reference equivalents.
---

`tutr course validate` and the Python SDK use Tutr's stable finding codes.
The Agent Courses reference reader uses different codes for some of the same rules.
This table maps the comparable findings from Agent Courses 0.1. A row can
name several codes because one reader may group rules the other reports separately.

| Rule | Tutr | Agent Courses reference |
| --- | --- | --- |
| Read a course manifest | `not-a-course`, `req-course-links` | `missing-course-file` |
| Read YAML frontmatter | `frontmatter` | `bad-frontmatter` (or `bad-rubric` in a rubric) |
| Declare a supported format version | `unsupported-spec` | `unsupported-spec`, `bad-field` for a missing or non-string version |
| Match the course name to its directory | `req-course-name` | `name-mismatch` |
| Provide valid course and lesson fields | `schema-course`, `schema-lesson` | `bad-field` |
| Declare a valid project option | `schema-course`, `req-project-source` | `bad-project` |
| Provide the lesson list and use recognised headings once | `req-course-headings`, `req-lesson-list` | `missing-lessons`, `duplicate-heading` |
| Link each lesson once and place it in a phase if phases are used | `req-lesson-list` | `bad-lesson-link`, `duplicate-lesson`, `lesson-outside-phase` |
| Give each lesson a valid, unique ID | `req-lesson-id-and-stage` | `bad-lesson-id`, `duplicate-lesson` |
| Provide a Goal and use recognised headings once | `req-lesson-headings` | `missing-goal`, `duplicate-heading` |
| Give checks, calls and objectives unique IDs | `req-check-declaration`, `req-call-id`, `req-objective-id` | `duplicate-id` |
| Name evidence in the same lesson | `req-objective-reference` | `unknown-evidence` |
| Provide a matching rubric for an explain-back | `req-rubric` | `missing-rubric`, `bad-rubric` |
| Provide valid quiz questions, options and key | `req-quiz` | `bad-quiz` |
| Keep relative links inside the course and out of tutor-only material | `req-course-links` | `bad-link`, `tutor-link` |
| Provide a verify sentence and positive and negative command fixtures | `missing-check-verify`, `missing-check-fixtures` | `missing-verify`, `missing-fixtures` |
| End with a demonstrate lesson | `final-stage` | `last-lesson-not-demonstrate` |
| Other shared authoring warnings | `unknown-key`, `missing-outcome`, `unlisted-lesson`, `unused-rubric`, `stage-without-check`, `understand-with-checks`, `demonstrate-without-explain-back` | Same codes |

Tutr-specific rules for resource safety and runner settings have no reference
equivalent. For example, `schema-videos` reports invalid Tutr companion videos
under `/metadata/tutr/videos`. The reference reader can report several errors for one document.
Tutr can stop at the first refusal, so the two diagnostic lists need not match.
