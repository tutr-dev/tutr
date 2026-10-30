# Teaching through the SDK

The session SDK applies teaching actions to one installed course and resumes its durable history.
It supports the explicit `HOST_ATTESTED_RC1` context.
The host supplies learner attribution and evidence reports; their honesty is assumed.

## Open an installed course

From a checkout containing the example course:

```python
from pathlib import Path

from tutr.course import HOST_ATTESTED_RC1, install_course
from tutr.session import Session, Start

workspace = Path("learning")
workspace.mkdir(exist_ok=True)
installed = install_course(
    Path("examples/minimal"), workspace=workspace, context=HOST_ATTESTED_RC1,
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

The example provides no host services.
Actions needing learner input or evidence refuse with `unsupported_capability` until those services are supplied.
The CLI still provides help and version output; learner commands are a later slice.

## Supply host reports

`tutr.host.HostServices` accepts optional learner-input, evidence and judgement services.
Implement the protocols in `tutr.host` and supply them when opening the session.
Each callback receives an operation binding issued by the session.
Return that exact binding in the typed report.

- Learner input confirms gates and reports whether a call belongs to the learner, tutor, a decline or an unverified source.
- Evidence reports a declared check's `pass`, `fail`, `error` or `not-run` outcome and its actual evidence origin.
- Judgement receives the pinned rubric and an ephemeral submission, and reports bounded criterion counts.

Wait for a real learner reply before confirming readiness.
Permission approval, silence and tutor decisions cannot stand in for that reply.
A binding prevents stale or inconsistent operation reuse; it does not authenticate a human.
The optional protected profile requires stronger authority that this implementation does not provide.
Stable courses retain their original interpretation through the reader and installation APIs.
They are not silently relabelled as host-attested RC1 sessions.

The [command adapter](commands.md) invokes supplied native permission and execution services.
Bounded project observation and model-judge adapters follow separately.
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

Lesson order, learner gates, required evidence and assessment entry are checked by the SDK.
A failed required check or judgement cannot produce a passing lesson.
A passed lesson can still have uncredited objectives when its calls are missing or not learner-owned.
Optional check failures do not block lesson passing, but cannot satisfy an objective depending on that check.
Skipped work never becomes passed work.

Private submissions are single use and stay out of events, projections and admission files.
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

After answering a quiz, `SessionView.quiz` reports correctness and whether to offer a revisit.
The trusted tutor view also receives the answered question's explanation.
The learner view excludes that raw tutor explanation and future answer keys.
Quiz feedback stays ephemeral and creates no objective credit.

## Keep audiences separate

The default learner view exposes learner-facing prompts and bounded progress.
`view(audience="tutor")` also supplies authored teaching guidance for a trusted tutor.
Adapt that guidance when teaching; do not copy raw tutor sections to learners.
Never serialise a full course definition as learner output.

During explain-back, the host must suspend project editing until the attempt is judged or the learner leaves that step.
Hints and quizzes create no objective credit.
Quiz answers and cursor state are ephemeral; reopening can restart the quiz without changing recorded progress.

Errors use `CourseError.code` and stable findings.
Examples include `stale_revision`, `request_conflict`, `invalid_action`, `invalid_admission`, `unsupported_capability` and `invalid_context`.
Callback failures produce a bounded `host_error`; private callback text is not retained in learning records.
