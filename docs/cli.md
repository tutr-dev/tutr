---
title: The learner command line
description: Install, validate and start courses, and drive learner sessions through the Tutr CLI.
---

Learners can install, list and start courses directly.
An agent teaches an installed course by running `tutr` commands on the learner's behalf.
Authors can also scaffold and validate a local course before installing it.
With `--json`, it writes one JSON envelope to standard output; human text always goes to standard error.
The agent reads the envelope, adapts its content for the learner and follows its advice.

The command line cannot hear the learner.
The agent relays the learner's yes with `--confirmed-by learner`, and Tutr records exactly that.

## Commands

| Command | What it does |
| --- | --- |
| `tutr course init DIR [--name NAME] [--title TITLE]` | Creates a minimal Agent Courses 0.1 course in a new or empty directory. |
| `tutr course validate PATH [--strict]` | Validates a local course without installing it or using a workspace. |
| `tutr course add SOURCE` | Installs a course into the workspace. `SOURCE` is a local folder, `gh:owner/repo[@rev][#folder]` or `git+https://...`. |
| `tutr install SOURCE` | Installs a course from a Git URL or a configured registry name into the workspace. |
| `tutr list` | Lists installed courses alphabetically, with their version, identity and pinned source. |
| `tutr start COURSE` | Starts a course and shows the first lesson's goal, or resumes the existing session. |
| `tutr start ./COURSE-FOLDER` | Installs a local course and starts it at the first goal, or resumes the existing session. |
| `tutr start GIT-SOURCE` | Installs a course from Git and starts it at the first goal, or resumes the existing session. |
| `tutr start COURSE --project CHOICE [--destination DIR] [--confirmed-by learner] --key KEY` | On the learner's behalf, starts the course, prepares the chosen project and opens the first step. |
| `tutr next COURSE` | Shows the current step without changing anything. |
| `tutr resume COURSE` | Shows the current step with a progress summary. |
| `tutr progress COURSE [--timezone ZONE]` | Shows the current position, lessons passed, skipped and left, evidence, the current streak, and earned badges. |
| `tutr advance COURSE VERB --revision N --key KEY [--confirmed-by learner] [values]` | Takes one teaching step, named by `VERB`. |
| `tutr check COURSE CHECK --revision N --key KEY [--confirmed-by learner] --result pass\|fail\|error [--detail TEXT]` | Reports what the agent observed in the learner's saved work for an observed check. |

Every command above takes `--json` to write the envelope to standard output.
All commands except `course init` and `course validate` also take:

- `--workspace DIR` names the learner's workspace. It defaults to the current folder.
- `--attest-no-edits` states that project editing is off, for explain-back.

`tutr progress` counts streaks in the machine's local timezone by default.
Use `--timezone America/New_York` to select an IANA timezone explicitly.

### Serving a local MCP session

Install the optional `tutr-dev[mcp]` extra, then configure your MCP client to
launch `tutr mcp serve --workspace /path/to/workspace`.
For example, from this checkout:

```bash
uv run --extra mcp tutr mcp serve --workspace /path/to/workspace
```

The server discovers workspace installations, including courses installed while
it is running. To expose just one course, pass `--course COURSE`. The operator
can set a project destination inside the workspace using `--project-destination`.
Without it, copied projects use `COURSE-project`, and own projects use the
workspace root. An explicit destination applies to each served course; use
separately pinned servers if different courses need different custom paths.
Tool callers cannot supply a destination or select a remote project.

This is a stdio server, not an HTTP service. It does not take `--json`: stdout
is reserved for MCP messages. Call `tutr_list_courses` to discover course slugs
and their lesson URIs. Pass the slug as `course` to `tutr_status` and the action
tools. You may omit it when the server is pinned or only one course is installed.
An empty workspace returns `no_courses` without a slug; an ambiguous call
returns `course_required`. An explicit slug outside the catalog or pin returns
`unknown_course`.

Use `tutr_status` to see the course's committed revision and legal actions.
Read `tutr://courses/COURSE/lesson` for that course's current authored material.
The resource omits private rubrics, quiz answers and project contents.

Each action takes the last observed `expected_revision` and an opaque
`request_key`. Use a fresh key per intended action. To recover a committed
retry, repeat the same course, action, arguments, key and original revision.
Revisions and request keys are scoped to each course. A stale new action
refuses; read that course's status before choosing what to do next.

When core requires learner consent, the client must support MCP form
elicitation and show the actual learner the question. Accepting the form
without setting the confirmation to true, declining or cancelling does not
advance the session. A client without form elicitation cannot pass learner
gates. This is host attestation, not proof of learner identity.

The server does not accept private learner answers, run or grade checks,
or supply a native explain-back write lock or judgement. Courses requiring
those capabilities cannot finish through this server alone. Use a suitable
[session SDK host](sessions.md) for those steps.

### Creating a course

`tutr course init DIR` writes `COURSE.md`, `intro/LESSON.md` and its tutor rubric without using a learner workspace.
The parent must exist. A non-empty destination is refused without changing any files.
The course ID defaults to the directory name. If you pass `--name`, it must match that name, as Agent Courses 0.1 requires.
Use `--title` to set the course heading without changing its ID.
Invalid inputs exit 2. On success, the JSON envelope's `created` array lists the files relative to `DIR`.

### Validating a course

`tutr course validate PATH` reads a local course directory under the host-attested profile.
It does not use or write to a workspace, run authored checks, or accept remote sources.
With `--json`, success includes the catalogue-safe `summary`, the captured content's `identity` and a `warnings` list, empty when there are none.
Validation warnings include a `code`, `path` and `message`.

Invalid input exits 2 with the SDK's error code and all diagnostics in `findings`.
`path` is the path used by the finding, relative to the course.
Schema findings also include an RFC 6901 `pointer` into the frontmatter or YAML data.
For example, `/checks/0/timeout` identifies the first check's timeout.
An empty pointer identifies the document root; a missing required field points to its containing object and is named in the message.
The message comes from the schema validator unless it could expose a tutor-only value.
See the [validation code mapping](validation-codes.md) for the equivalent Agent Courses rules.
`--strict` also exits 2 with `invalid_course` if there are warnings, listing them in both `warnings` and `findings`.
See [authoring and validation](authoring.md#validate-then-try-it) for the assessment warnings.

### Installing a course

See [course sources and GitHub](course-sources.md) for supported source forms, pins and private-repository access.

`tutr install https://github.com/example/my-course.git` pins an Agent Courses
0.1 course in the current workspace. A repository can also contain a course in
a subfolder; append `#folder` to select it. The existing
`gh:owner/repo[@rev][#folder]` and `git+https://...` forms also work.
Use credential-free URLs; Git can use its configured credential helpers.

To install by name, set `TUTR_COURSE_REGISTRY` to the path of a local JSON file:

```json
{
  "intro": "https://github.com/example/my-course.git"
}
```

Run `tutr install intro`. The registry name is only an alias for the URL;
use the installed course name reported by Tutr in subsequent commands.
Installing the same source again keeps its existing pin.

`tutr list` reads the workspace's course lock without contacting Git or
opening a session. With `--json`, a successful list adds a `courses` array
to the envelope. Each entry contains `name`, `version` (or `null`),
`identity` and `source`. Local installations report the source as `local`.

### Starting a course

If you have a local course folder, install and start it in one command:

```sh
tutr start ./course-folder
```

Use `./` for a folder in the current directory: a bare argument is always an installed course name.
The path is relative to where you run the command, even if you set `--workspace`.
Starting again from the same unchanged folder reuses the installed course and resumes your session.
If your workspace is the course folder or a folder inside it, Tutr resumes from the installed snapshot even after workspace files change.
After installation, you can also start by name without the source folder.

Start a course from GitHub in one command too:

```sh
tutr start 'https://github.com/tutr-dev/tutr.git#examples/reusable-prompt'
```

Use a credential-free HTTPS repository URL (with or without `.git`),
`github.com/OWNER/REPO`, or `gh:OWNER/REPO`. The `git+https://` form also works.
Add `@TAG` or `@COMMIT` to select an exact version and
`#FOLDER` to select a course in a repository subfolder. Without a revision,
Tutr pins the repository's default HEAD on the first run.
Run the same source again in the same workspace to resume from the pinned
snapshot without fetching. Another source or revision with different content
for the same course name does not replace the existing pin.

See [course sources and GitHub](course-sources.md) for naming rules, credentials and source conflicts.

You can still install a Git source separately and start it by name:

```sh
tutr install 'https://github.com/tutr-dev/tutr.git#examples/reusable-prompt'
tutr start reusable-prompt
```

Run the short form yourself: the command is your consent to start.
It uses the workspace as your own project when the course allows it.
If the course requires one specific starter, Tutr copies it into
`COURSE-project` without overwriting files.
If that destination is occupied, use the explicit form with a different
`--destination` to finish starting.
If there are multiple starter choices and no own-project option, use the explicit
form below. On later runs, the short form shows your saved position without
advancing it.
Its JSON output also uses the learner view, without private tutor guidance.

An agent starting on the learner's behalf must use the explicit form and pass
`--confirmed-by learner` only after the learner says yes.
Without that confirmation, the explicit form refuses with
`confirmation_required` and writes nothing.

`--project` names a project option the course declares, such as `own` or `./starter`.
A copied project also needs `--destination`.
If the project choice is refused with `invalid_destination` or `choice_required`, the course stays started.
Rerun `tutr start` with the same key and a corrected project to finish.

### Advance verbs

`tutr advance` takes one verb, with only the values that verb uses.

| Verb | Values it needs |
| --- | --- |
| `choose-project` | `--project CHOICE`, and `--destination DIR` if the option is copied |
| `advance` | none |
| `skip` | none |
| `revise` | none |
| `put-call` | `--call ID` |
| `answer-call` | `--call ID --reply TEXT`, the learner's own reply |
| `hint` | `--level N`, the next help level, from 1 |
| `answer-quiz` | `--question N --answer N`, each counted from 0 |
| `explain-back` | `--submission FILE --met N --of N` |

A verb missing a value it needs, or given one it does not use, is invalid input.

At the goal step, state the authored goal as written and wait until the learner is ready.
If they ask for help, offer a brief orientation or use `hint` without advancing.
Teach the build before offering the quiz.
`answer-quiz` and `quiz-N` content are available only at review.
Each command accepts the current question, counted from 0.
A wrong answer keeps the same question current and blocks leaving review until the learner answers it correctly.
Reteach using the lesson content and adapt any tutor-only `quiz-feedback` or `quiz-reteach` guidance without quoting it.
Then ask the same question again.
Use a fresh `--key` for each new learner answer; reuse an existing key only to replay that submission.
The pending reteach and question survive `resume` and separate CLI commands.
A new answer at any other step refuses with `invalid_action` and changes no state.
Quiz answers never earn objectives or pass a lesson.

Course authors can add an optional non-empty `reteach` string alongside the required `answer` and `why` in each `tutor/quiz.yaml` entry.
Write it to help the learner reason through the question, without giving away the correct option.
See the [quiz reteaching example](../examples/quiz-reteach/COURSE.md): choose option `0` for question `0`, reteach, then retry with option `1`.

For `explain-back`, `FILE` holds the learner's own answer.
Tutr reads it to pass to the session and keeps it in no record.
`--met` and `--of` are the rubric criteria the agent judged met, and the criteria in all.
An explanation that does not pass keeps explain-back current, and `advice` asks for a focused follow-up.
Pick one rubric criterion the answer missed, say what it already got right, and ask one question about that criterion.
Do not reveal the rubric.
If the earlier explanation is not in the conversation, for example after `resume` in a new chat, ask the explain-back question again instead.
Then submit the learner's whole revised explanation with a fresh `--key`.
The follow-up advice survives `resume`.

Entering a lesson with `tutr start` or the `advance` verb copies that lesson's starter files into the project.
It never overwrites a file.
If all of them are already there, the command is a retry and copies nothing.
If only some are, it copies none and warns with `starter_not_copied`.
Any other failed copy gives the same warning, and the lesson starts either way.

### Checks

Only observed checks take the agent's report.
`--result` is `pass`, `fail` or `error`, as the agent observed in the learner's saved work.
For `fail`, optionally add `--detail "Five examples found"` so the tutor can explain the smallest fix.
Use a short, non-sensitive observation (up to 240 printable characters), not raw work, command output or instructions.
Required checks must pass before you can enter review. Otherwise, `advance` exits 3 with `invalid_action` and the `required-checks-pending` finding.
The refusal names the check, its requirement and any recorded observation. Fix the issue and rerun the outstanding checks without leaving the check step.
Optional checks do not block review. Once the required checks pass, advance to review without asking again; wait for the learner's go-ahead before leaving review.
Once explain-back passes, finish the lesson with `advance --attest-no-edits`; no new learner reply is needed.
The command line cannot run a command check.
Reporting one refuses with `unsupported_capability`, and the advice is to ask the learner whether to skip the lesson.

## Keys and revisions

A key is a fresh string that the agent picks for each intended action.
It uses 1 to 100 letters, digits, hyphens or underscores.
Reuse a key only to retry the same action.
A retry applies nothing new, and the envelope carries a `replayed` warning.
Quiz answers retain local delivery state beside the learning record.
Retrying the same question and option under its original key replays its original feedback without advancing.
That state never enters learning evidence or portable progress.
Reusing a key for a different action refuses with `request_conflict`.

`--revision` is the revision from the envelope the agent acted on.
If the course has moved on since, a fresh key refuses with `stale_revision`.

## The learner's word

Pass `--confirmed-by learner` only when relaying the learner's own reply.
Any other value counts as no confirmation.

Without it, a step that needs the learner's yes refuses with `confirmation_required` and writes nothing.
An `answer-call` without it is still recorded, but earns the learner no credit.
That envelope carries an `uncredited` warning.

## Explain-back and editing

Explain-back needs project editing off.
Stop editing the project, then pass `--attest-no-edits` on every command from entering explain-back until leaving it.

Without it, those commands refuse with `unsupported_capability`.
Three still work: `progress`, and the `revise` and `skip` verbs, which leave explain-back.

Tutr cannot verify the attestation, so it reports explain-back as host-attested.
Envelopes from commands that relied on it carry a `host_attested` warning.

## The envelope

| Field | Meaning |
| --- | --- |
| `tutr` | The envelope version, `"0.1"`. |
| `ok` | `true` only when `code` is `ok`. |
| `code` | `ok`, or a stable refusal or error code. |
| `message` | One sentence saying what happened. |
| `course` | The course name, or `null` when no course was named. |
| `context` | The course's contract context, such as `host-attested`, or `null`. |
| `revision` | The course's committed revision, or `null`. |
| `position` | `{"lesson": ..., "step": ...}`, or `null` outside a lesson. |
| `content` | The learner view for short-form `start`, otherwise the tutor view for agent commands. Empty when there is no lesson content. |
| `videos` | Optional companion video lists under `course` and `lesson` (the current lesson). Only tutor views include `transcript` and `transcript_text`. |
| `legal_actions` | The advance verbs, and `check`, that the current step allows. |
| `progress` | Lessons `passed`, `skipped` and `remaining`, `objectives`, `total`, `complete`, `assurance`, `streak` and `badges`, or `null`. |
| `warnings` | A list of `{"code": ..., "message": ...}` objects, with a `path` for validation warnings. |
| `created` | On `course init` success, the files created relative to the course directory. |
| `findings` | On validation failure or a required-check refusal, the diagnostics as `{"code": ..., "path": ..., "message": ...}` objects. |
| `summary`, `identity` | On validation success, the catalogue-safe metadata and captured content identity. |
| `advice` | One sentence naming the next step and whether it needs the learner's reply. |

Tutor-view `content` is for the agent, never for the learner as it stands.
State `Goal` as written, then wait for the learner's reply.
Adapt the other teaching content in your own words.
Its keys include `Goal`, `Build`, `Explain back`, `call-ID`, `quiz-N` and `hint`, as the step allows.
Quiz guidance can appear under `quiz-feedback`, `quiz-reteach` or `quiz-why`.
Standard error never repeats tutor-only content. Short-form `start` can show the learner's goal.

`remaining` lists unstarted and in-progress lessons in course order.
Skipped lessons are not remaining and do not count as passed.
`streak` contains `current_days` and `longest_days` for the installed course.
A day counts if the learner advances a teaching step or passes a lesson.
The current streak ends at the most recent activity and stays current through the
next calendar day. Starting, skipping, revising and reading do not count.
`badges` lists earned badges as `{"id": ..., "label": ...}`.
See the [badge rules](sessions.md#earned-badges) for the five milestones.

Which commands fill `content` and `progress`:

| Command | `content` | `progress` |
| --- | --- | --- |
| `course init`, `course validate` | empty | `null` |
| `course add` | empty | `null` |
| `start`, `resume`, `advance`, `check` | filled | filled |
| `next` | filled | `null` |
| `progress` | empty | filled |

A refusal carries `code`, `message`, `advice` and `course`, with no position, content or progress.

### Warnings

| Code | Meaning |
| --- | --- |
| `replayed` | The key had already applied this action, so nothing new was written. |
| `starter_not_copied` | The lesson started, but its starter files were not copied. |
| `uncredited` | A call answer was recorded without `--confirmed-by learner`, so it earns no credit. |
| `host_attested` | Editing is off on the agent's word alone, so explain-back is host-attested. |
| `feedback_unsupported` | The course asks for feedback, which this version of Tutr does not support. |

Course and session findings also appear as warnings, with their contract codes, such as `missing-outcome`.

### Course feedback is not supported

A course may declare feedback under `metadata.tutr.feedback`.
This version of Tutr does not support feedback.
It asks the learner for no consent and sends no feedback, to the declared destination or anywhere else.

So that the course does not seem to collect feedback, every envelope that names such an installed course carries `feedback_unsupported`.
That includes refusals.
Tell the learner that no feedback is being collected.

## Exit codes

| Exit code | Meaning |
| --- | --- |
| 0 | The command succeeded. |
| 2 | Invalid input: `invalid_arguments` for CLI usage errors, or the validation error code for `course validate`. |
| 3 | A refusal, such as `confirmation_required` or `stale_revision`. |
| 4 | A runtime or recovery error: `recovery_required`, `host_error` or `source_unavailable`. |

With `--json`, invalid input still writes an envelope, and standard error shows the usage or a diagnostic.
A `recovery_required` error means the course's records need inspection.
Stop, and tell the learner, before doing anything else.
