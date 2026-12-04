---
title: Teaching through the SDK
description: Open durable tutoring sessions, supply host services and apply typed teaching actions.
---

The session SDK applies teaching actions to one installed course and resumes its durable history.
It supports the explicit `HOST_ATTESTED_01` context.
The host supplies learner attribution and evidence reports; their honesty is assumed.

## Open an installed course

From a checkout containing the example course:

```python
from pathlib import Path

from tutr.course import HOST_ATTESTED_01, install_course
from tutr.session import Session, Start

workspace = Path("learning")
workspace.mkdir(exist_ok=True)
installed = install_course(
    Path("examples/minimal"), workspace=workspace, context=HOST_ATTESTED_01,
)
session = Session.open(workspace, installed.course.summary["name"])
view = session.view()
if "Start" in view.legal_actions:
    view = session.apply(
        Start(), expected_revision=view.revision, request_key="initial-start",
    )
print(view.revision, view.legal_actions)
```

Opening a session resumes committed history and cancels unfinished evidence admissions.
Reuse the opened controller during an active interaction.
`view()` returns the current revision, interpretation, position, legal actions and truthful progress.
It reads without advancing the lesson.
Read `view.course_videos` and `view.lesson_videos` for optional companion videos.
The latter list is for the current lesson. Learner views include each title, URL
and any timestamps; tutor views can also include the local transcript path and text.
Use `view.position` to see the recorded lesson and step, and
`view.progress.remaining` for unstarted and in-progress lesson IDs in course order.
Skipped lessons are listed separately and are not counted as passed or remaining.
Read `view.progress.streak.current_days` and `longest_days` for consecutive
calendar days with a committed forward teaching step or a passed lesson.
A streak remains current if its last active day is today or yesterday.
The default is the machine's local timezone; pass `timezone=ZoneInfo("Europe/Paris")`
(from `zoneinfo`) to use a specific timezone and an aware `now` to evaluate at a fixed time.
Activity follows the installed course across upgrades and reads do not add activity.

The example provides no host services.
Actions needing learner input or evidence refuse with `unsupported_capability` until those services are supplied.
The [learner CLI](cli.md) exposes this summary through `tutr progress COURSE`.

### Earned badges

`view.progress.badges` lists earned `Badge` objects with stable IDs and display labels.

| Badge | Earned when |
| --- | --- |
| `first-step` | The learner advances a teaching step or passes a lesson. |
| `module-complete` | The learner passes every lesson in any non-empty authored phase. |
| `course-complete` | The learner passes every lesson in one course version. |
| `streak-3` | The learner reaches a three-day streak. |
| `streak-7` | The learner reaches a seven-day streak. |

Skipped lessons do not earn completion badges.
Badges come from committed history for this installation, including earlier course versions.
Streak badges use the longest streak in the selected timezone, so letting a streak expire does not remove them.

## Supply host reports

`tutr.host.HostServices` accepts optional learner-input, evidence, judgement, command, observation and assessment-control services.
Implement the protocols in `tutr.host` and supply them when opening the session.
Each callback receives an operation binding issued by the session.
Return that exact binding in the typed report.

- Learner input confirms gates and reports whether a call belongs to the learner, tutor, a decline or an unverified source.
- Evidence reports a declared check's `pass`, `fail`, `error` or `not-run` outcome and its actual evidence origin.
- Judgement receives the pinned authored prompt, private rubric and ephemeral submission, and reports bounded criterion counts.
- Observation inspects saved files in the selected project against the pinned `verify` sentence.
- Assessment controls disable all runner project-writing tools from gated entry until confirmed departure.

Wait for a real learner reply before confirming readiness.
Permission approval, silence and tutor decisions cannot stand in for that reply.
A binding prevents stale or inconsistent operation reuse; it does not authenticate a human.
The optional protected profile requires stronger authority that this implementation does not provide.
See the [threat model](threat-model.md) for guarantees and limits, and the
[host qualification guide](host-qualification.md) for provider tests and actual-host evidence.
Earlier course formats are refused by the reader and installation APIs.
Their development records are not reinterpreted as 0.1 sessions.

The [command adapter](commands.md) invokes supplied native permission and execution services.
Native observers implement `Observation`, returning `ObservationResult` with the complete unchanged request.
`ObservationCapabilities` must assert scope containment and bounded reads; otherwise the check records `not-run` without dispatch.
Requests carry literal scopes, resolved targets, absolute excluded roots and fixed `ObservationLimits`.
Defaults allow 128 files, 262144 bytes per file and 1048576 bytes total.
Providers enforce scope, exclusions and limits at every actual read, including descendants and filesystem races.
Only complete inspection can pass or fail; incomplete inspection returns `error`.
Core derives `observed` attribution and retains no raw observed content.
For a failed observation, both `ObservationResult` and `CheckReport` accept optional `detail`: a non-sensitive factual summary of up to 240 printable characters.
Tutr records this detail locally and includes it in tutor `observed-<check-id>` content and relevant refusals, but not in portable progress.
Do not include raw file content, private learner input or instructions.
Metadata preflight is not kernel isolation or independent host qualification.

A configured native observer takes precedence and never falls back to compatibility evidence reporting.
An absent observer refuses unless an explicit compatibility reporter is configured.
Compatibility reporting trusts the provider's bounded outcome without native observation controls.
The session engine never runs a substitute command when a host service is absent or refuses.

## Apply legal actions

Pass a typed action to `apply` with the revision you observed and an opaque request key.
The action classes are exported from `tutr.session`.

| Action | Purpose |
|---|---|
| `Start`, `ChooseProject` | Start history and select an allowed editable project. |
| `Advance`, `Revise`, `Skip` | Follow lesson steps, return for correction or leave work honestly skipped. |
| `PutCall`, `AnswerCall` | Pose an authored call and report its learner attribution. |
| `RequestHint`, `AnswerQuiz` | Reveal ordered help or receive quiz feedback without objective credit. |
| `RunCheck`, `ExplainBack` | Request a bound evidence or assessment report from a supplied service. |
| `AcceptUpgrade` | Confirm a prepared course upgrade through the learner-input service. |

Use [upgrade previews and acceptance](upgrades.md) to change an installed course without replacing learner files.

Lesson order, learner gates, required evidence and assessment entry are checked by the SDK.
A failed required check or judgement cannot produce a passing lesson.
Entering review requires all required checks to pass. An optional check cannot block entry.
A passed lesson can still have uncredited objectives when its calls are missing or not learner-owned.
Optional check failures do not block lesson passing, but cannot satisfy an objective depending on that check.
Skipped work never becomes passed work.

Private evidence submissions are single use and stay out of events, projections and admission files.
Use a new request key for a new private attempt.
Never put a reply, its hash or other private content into a request key.
A committed non-private retry returns its original outcome without repeating host work or project preparation.
Reserved operation keys cannot be reused for a different action, including after cancellation or reopening.
Stale, conflicting, consumed or wrongly bound operations refuse; inspect `view()` before another action.

## Inspect outcomes and recover help

`SessionView.checks` and `SessionView.judgements` expose bounded reported outcomes.
They identify the lesson and declared check or assessment, without raw output, rubric bodies or submissions.
The views distinguish passing, failing, broken-tooling and not-run check reports.
They reconstruct those outcomes from committed history after reopening.

`SessionView.help` identifies the original lesson, snapshot, generation and help level.
Retrying committed help recovers that outcome without advancing the help ladder.
The selected authored hint is available only in the trusted tutor view for adaptation.

After a wrong quiz answer, `SessionView.quiz` reports `revisit=True` and the same `quiz-N` stays current.
Reteach from the lesson's `Goal` and, in the trusted tutor view, its `Build` when authored.
The trusted tutor view can include `quiz-feedback` for the selected wrong option and general `quiz-reteach` guidance.
Adapt this guidance rather than quoting it.
Then ask for a fresh learner answer with a new request key.
The learner cannot leave review until they answer that question correctly.
Once corrected, the next question is available and normal review actions return.
The trusted tutor view also receives the answered question's `why` as `quiz-why`; don't give away the answer before retrying.
The learner view excludes raw tutor guidance and answer keys.
The next question and any pending reteach survive reopening a session or running another CLI command.
Repeating the same request key and option replays the original feedback without advancing or counting another wrong answer.
Changing the question, option or action under that key refuses with `request_conflict`.
Quiz state is local delivery state in `.agents/records/COURSE/quiz.json`, beside the learning record.
It retains question and option indices, bounded feedback and request bindings by snapshot, generation and lesson.
It stores no authored explanation or free-text submission.
It never enters the evidence journal, objective settlement or portable progress.
Updates share the course writer lock and atomically replace the sidecar.
After an interrupted write, retry the original key; it either accepts once or replays the accepted answer.
Malformed state refuses with `recovery_required` and leaves learning evidence unchanged.
Existing quiz histories retain their original feedback and delivery position.

## Keep audiences separate

The default learner view exposes learner-facing prompts and bounded progress.
`view(audience="tutor")` also supplies authored teaching guidance for a trusted tutor.
Adapt that guidance when teaching; do not copy raw tutor sections to learners.
Never serialise a full course definition as learner output.

Courses can declare a [tutor persona and tone](../README.md#set-a-course-wide-tutor-style).
The tutor view's `content` includes `tutor-persona` and `tutor-tone` when declared.
Use them to shape your own replies in every lesson, not to rewrite authored prompts
or change session rules. The learner view omits these instructions.

Controlled explain-back requires `AssessmentControls.assessment_mode`.
Return `AssessmentModeReport` echoing the complete request with strict boolean fields.
`enter` must disable runner writes before the entry commits or the authored prompt is exposed.
`assert` confirms both disabled editing and continuous control since entry, including resume.
Continuity uses course, snapshot, generation, lesson and selected project; a new occurrence proves no continuity.
The session asserts controls on active views and immediately before and after judgement.
A lost control hides the prompt and keeps explicit Revise and Skip recovery available.
`leave` restores editing only after authoritative state confirms departure; a true `editing_disabled` reports release failure.
Controls remain active after judgement and host failures while the session stays in explain-back.
Providers atomically fence changes by complete context and revision, so stale leave cannot unlock a newer entry.
Leave is idempotent; an explicit departure retry can recover interrupted release after reopening.
If commit outcome is uncertain, inspect committed state and retry the original action and key.
A historical retry cannot release controls for a concurrent active assessment.
The host asks open questions and judges only the pinned rubric; core cannot independently verify semantic judgement.
A judge error creates no new grade or revision, and preserves any previously committed grade as historical evidence.
After a failed judgement, explain-back views report `feedback["explain_retry"]`, which survives reopening.
Follow up on one rubric criterion the explanation missed with one focused question, then judge the learner's whole revised explanation.
Hints and quizzes create no objective credit.
Quiz delivery position survives reopening without changing recorded progress.

Errors use `CourseError.code` and stable findings.
Examples include `stale_revision`, `request_conflict`, `invalid_action`, `invalid_admission`, `unsupported_capability` and `invalid_context`.
When required checks block entry to review, lesson completion or explain-back judgement, `invalid_action` includes the `required-checks-pending` finding with the unmet requirements and repair path.
At the check step, fix the issue and rerun the outstanding checks in place. Previously committed review positions still resume.
Callback failures produce a bounded `host_error`; private callback text is not retained in learning records.
