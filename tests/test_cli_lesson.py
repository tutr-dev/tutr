"""An installed `tutr` works through lessons with `advance` and `check` alone."""

import json
import shutil
from importlib.resources import files
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from tutr.session import Session

ROOT = Path(__file__).resolve().parents[1]
MINIMAL = ROOT / "examples" / "minimal"
REUSABLE_PROMPT = ROOT / "examples" / "reusable-prompt"
# Its first lesson declares a command check, which the command line cannot run.
COMMAND_COURSE = ROOT / "tests/fixtures/contracts/0.1/examples/starter-project"
REPLY = "A weekly plan for my allotment."
LEARNER = ("--confirmed-by", "learner")
ATTEST = ("--attest-no-edits",)


@pytest.fixture
def cli(consumers, tmp_path):
    consumer = consumers("wheel", "learner lesson command line mismatch")
    courses = tmp_path / "courses"
    for source in (MINIMAL, COMMAND_COURSE, REUSABLE_PROMPT):
        shutil.copytree(source, courses / source.name)
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    schema = json.loads(
        files("tutr")
        .joinpath("resources", "tutr", "schemas", "cli.schema.json")
        .read_text()
    )
    validator = Draft202012Validator(schema)

    class Cli:
        course_sources = courses

        def __init__(self):
            self.workspace = workspace
            self.revision = None

        def run(self, *args):
            result = consumer.run(
                consumer.console, *args, "--workspace", workspace, "--json"
            )
            value = json.loads(result.stdout)
            validator.validate(value)
            assert result.stderr
            return result.returncode, value

        def ok(self, *args):
            code, value = self.run(*args)
            assert (code, value["ok"], value["code"]) == (0, True, "ok"), value
            if value["revision"] is not None:
                self.revision = value["revision"]
            return value

        def refused(self, code, *args):
            exit_code, value = self.run(*args)
            assert (exit_code, value["ok"], value["code"]) == (3, False, code), value
            assert value["advice"]
            return value

        def begin(self, course, *project):
            self.ok("course", "add", courses / course)
            return self.ok(
                "start", course, *project, *LEARNER, "--key", f"start-{course}"
            )

        def advance(self, course, verb, key, *extra, revision=None):
            current = self.revision if revision is None else revision
            return (
                "advance",
                course,
                verb,
                "--revision",
                str(current),
                "--key",
                key,
                *extra,
            )

        def check(self, course, check, key, result, *extra):
            return (
                "check",
                course,
                check,
                "--revision",
                str(self.revision),
                "--key",
                key,
                "--result",
                result,
                *extra,
            )

        def progress(self, course):
            return self.ok("progress", course)["progress"]

        def portable(self, course):
            path = workspace / ".agents" / "courses" / course / "progress.json"
            return json.loads(path.read_text())

    return Cli()


def at(view):
    return (view["position"]["lesson"], view["position"]["step"])


def warnings(view):
    return {item["code"] for item in view["warnings"]}


def test_course_tutor_style_carries_across_lessons_and_resume(cli):
    course = "reusable-prompt"
    style = {
        "tutor-persona": "A writing coach who helps learners sharpen their own ideas.",
        "tutor-tone": "Warm, plainspoken and concise.",
    }
    started = cli.begin(course, "--project", "own")
    assert at(started) == ("choose", "goal")
    assert {key: started["content"][key] for key in style} == style

    cli.ok(*cli.advance(course, "skip", "skip-choose", *LEARNER))
    entered = cli.ok(*cli.advance(course, "advance", "enter-write"))
    assert at(entered) == ("write", "goal")
    assert {key: entered["content"][key] for key in style} == style
    assert cli.ok("resume", course)["content"] == entered["content"]

    learner = Session.open(cli.workspace, course).view()
    assert learner.content == {"Goal": entered["content"]["Goal"]}
    assert cli.ok("progress", course)["content"] == {}


def test_companion_videos_follow_the_current_lesson_and_audience(cli):
    root = cli.course_sources / "minimal"
    private = "Private transcript for the tutor.\n"
    (root / "intro" / "tutor" / "captions.txt").parent.mkdir(exist_ok=True)
    (root / "intro" / "tutor" / "captions.txt").write_text(private, encoding="utf-8")
    course_video = {"url": "https://video.example/course", "title": "Introduction"}
    lesson_video = {
        "url": "https://video.example/lesson#chapter-1",
        "title": "Choose a goal",
        "start": "00:30",
        "end": "00:01:00",
    }
    for path, video in [
        ("COURSE.md", course_video),
        ("intro/LESSON.md", {**lesson_video, "transcript": "tutor/captions.txt"}),
    ]:
        source = root / path
        header, body = source.read_text(encoding="utf-8").split("\n---\n", 1)
        source.write_text(
            f"{header}\nmetadata:\n  tutr:\n    videos: {json.dumps([video])}"
            f"\n---\n{body}",
            encoding="utf-8",
        )

    tutor = cli.begin("minimal", "--project", "own")
    assert tutor["warnings"] == []
    assert tutor["videos"] == {
        "course": [course_video],
        "lesson": [
            {
                **lesson_video,
                "transcript": "tutor/captions.txt",
                "transcript_text": private,
            }
        ],
    }
    assert "Goal" in tutor["content"]
    learner = cli.ok("start", "minimal")
    assert learner["videos"] == {"course": [course_video], "lesson": [lesson_video]}
    assert learner["content"] == {"Goal": tutor["content"]["Goal"]}

    session = Session.open(cli.workspace, "minimal")
    assert session.view().lesson_videos[0].transcript is None
    assert session.view().lesson_videos[0].transcript_text is None
    trusted = session.view(audience="tutor")
    assert trusted.lesson_videos[0].transcript_text == private
    assert private.strip() not in repr(trusted)

    cli.ok(*cli.advance("minimal", "skip", "skip-intro", *LEARNER))
    next_lesson = cli.ok(*cli.advance("minimal", "advance", "enter-make"))
    assert at(next_lesson) == ("make", "goal")
    assert next_lesson["videos"] == {"course": [course_video], "lesson": []}


def test_learner_can_request_an_authored_hint_at_the_goal(cli):
    course = "reusable-prompt"
    cli.begin(course, "--project", "own")
    cli.ok(*cli.advance(course, "skip", "skip-choose", *LEARNER))
    goal = cli.ok(*cli.advance(course, "advance", "enter-write"))

    assert at(goal) == ("write", "goal")
    request = cli.advance(course, "hint", "goal-help", "--level", "1", *LEARNER)
    helped = cli.ok(*request)
    assert "hint" in goal["legal_actions"]
    assert "hint" in goal["advice"]
    assert "hint" not in goal["content"]
    assert at(helped) == at(goal)
    assert helped["progress"] == goal["progress"]
    assert helped["content"]["hint"] == (
        "Start from the last time you did this task by hand. "
        "Write down what you asked for."
    )
    assert "Adapt the hint" in helped["advice"]
    assert "hint" not in Session.open(cli.workspace, course).view().content

    cli.refused("confirmation_required", *cli.advance(course, "advance", "leave-goal"))
    built = cli.ok(*cli.advance(course, "advance", "leave-goal", *LEARNER))
    assert at(built) == ("write", "build")


@pytest.mark.parametrize(("level", "kind"), [(1, "reteach"), (2, "worked-example")])
def test_help_at_goal_without_authored_hints_orients_learner(cli, level, kind):
    course = "minimal"
    goal = cli.begin(course, "--project", "./starter", "--destination", "plan")
    assert "Build" not in goal["content"]
    for prior in range(1, level):
        cli.ok(
            *cli.advance(
                course, "hint", f"help-{prior}", "--level", str(prior), *LEARNER
            )
        )
    helped = cli.ok(
        *cli.advance(course, "hint", f"help-{level}", "--level", str(level), *LEARNER)
    )
    assert at(helped) == at(goal) == ("intro", "goal")
    assert helped["progress"] == goal["progress"]
    assert helped["message"] == f"Gave help level {level} ({kind})."
    assert "hint" not in helped["content"]
    assert helped["content"]["Build"] == (
        "Ask the learner what matters to them and discuss a manageable first step."
    )
    assert helped["advice"] == (
        "Give a brief orientation from the goal and any build outline; "
        "advancing needs the learner's reply."
    )
    assert "Build" not in Session.open(cli.workspace, course).view().content


def test_minimal_course_completes_through_cli(cli, tmp_path):
    started = cli.begin("minimal", "--project", "./starter", "--destination", "plan")
    assert at(started) == ("intro", "goal")

    built = cli.ok(*cli.advance("minimal", "advance", "goal-done", *LEARNER))
    assert at(built) == ("intro", "build")
    report = cli.ok("progress", "minimal", "--timezone", "UTC")
    assert report["progress"]["streak"] == {"current_days": 1, "longest_days": 1}
    assert "current streak: 1 day." in report["message"]
    assert report["progress"]["badges"] == [{"id": "first-step", "label": "First step"}]
    assert "Earned badges: First step." in report["message"]
    helped = cli.ok(
        *cli.advance("minimal", "hint", "first-hint", "--level", "1", *LEARNER)
    )
    assert at(helped) == ("intro", "build")
    calls = cli.ok(*cli.advance("minimal", "advance", "to-calls"))
    assert at(calls) == ("intro", "calls")
    assert {"put-call", "answer-call"} <= set(calls["legal_actions"])
    cli.ok(*cli.advance("minimal", "put-call", "ask-goal", "--call", "choose-goal"))
    answered = cli.ok(
        *cli.advance(
            "minimal",
            "answer-call",
            "goal-answer",
            "--call",
            "choose-goal",
            "--reply",
            REPLY,
            *LEARNER,
        )
    )
    assert "uncredited" not in warnings(answered)
    assert at(cli.ok(*cli.advance("minimal", "advance", "intro-review"))) == (
        "intro",
        "review",
    )
    cli.ok(*cli.advance("minimal", "advance", "intro-done", *LEARNER))
    assert cli.progress("minimal")["passed"] == ["intro"]

    entering = cli.advance("minimal", "advance", "enter-make")
    made = cli.ok(*entering)
    assert at(made) == ("make", "goal")
    plan = cli.workspace / "plan" / "plan.md"
    assert plan.read_bytes() == (MINIMAL / "make" / "starter" / "plan.md").read_bytes()
    # The learner's edit survives a retry, because starter copies never overwrite.
    plan.write_text("# My plan\n\nGoal: grow herbs\n\nNext step: buy pots\n")
    again = cli.ok(*entering)
    assert (again["revision"], at(again)) == (made["revision"], ("make", "goal"))
    assert "replayed" in warnings(again)
    assert "Goal: grow herbs" in plan.read_text()

    cli.ok(*cli.advance("minimal", "advance", "make-goal", *LEARNER))
    checking = cli.ok(*cli.advance("minimal", "advance", "to-check"))
    assert at(checking) == ("make", "check")
    assert "check" in checking["legal_actions"]
    checked = cli.ok(
        *cli.check("minimal", "plan-present", "plan-seen", "pass", *LEARNER)
    )
    assert checked["revision"] == checking["revision"] + 1
    assert "All required checks passed" in checked["advice"]
    assert "this needs no learner reply until review" in checked["advice"]
    cli.ok(*cli.advance("minimal", "advance", "make-review"))
    cli.ok(*cli.advance("minimal", "advance", "make-done", *LEARNER))
    assert cli.progress("minimal")["passed"] == ["intro", "make"]

    cli.ok(*cli.advance("minimal", "advance", "enter-finish"))
    review = cli.ok(*cli.advance("minimal", "advance", "finish-goal", *LEARNER))
    assert at(review) == ("finish", "review")
    explaining = cli.ok(
        *cli.advance("minimal", "advance", "start-explaining", *LEARNER, *ATTEST)
    )
    assert at(explaining) == ("finish", "explain-back")
    assert "explain-back" in explaining["legal_actions"]
    assert explaining["content"]["Explain back"]
    assert "host_attested" in warnings(explaining)
    vague = tmp_path / "vague.txt"
    vague.write_text("Pots are good.")
    failed = cli.ok(
        *cli.advance(
            "minimal",
            "explain-back",
            "vague-explanation",
            "--submission",
            vague,
            "--met",
            "0",
            "--of",
            "2",
            *ATTEST,
        )
    )
    assert "0 of 2 criteria met, which did not pass" in failed["message"]
    assert at(failed) == ("finish", "explain-back")
    resumed = cli.ok("resume", "minimal", *ATTEST)
    for envelope in (failed, resumed):
        assert "rubric criterion it missed" in envelope["advice"]
        assert "ask the explain-back question again instead" in envelope["advice"]
        assert "one focused question" in envelope["advice"]
        assert "without revealing the rubric" in envelope["advice"]
        assert envelope["advice"].endswith("this needs the learner's reply.")
        assert envelope["content"]["rubric"]
    unattested = cli.ok("progress", "minimal")
    assert "criterion it missed" not in unattested["advice"]
    assert "--attest-no-edits" in unattested["advice"]
    answer = tmp_path / "explanation.txt"
    answer.write_text("Buying pots first means the herbs can be planted this week.")
    judged = cli.ok(
        *cli.advance(
            "minimal",
            "explain-back",
            "my-explanation",
            "--submission",
            answer,
            "--met",
            "2",
            "--of",
            "2",
            *ATTEST,
        )
    )
    assert judged["revision"] == failed["revision"] + 1
    assert "criterion it missed" not in judged["advice"]
    assert "finish the course" in judged["advice"]
    assert "this needs no learner reply" in judged["advice"]
    assert "--attest-no-edits" in judged["advice"]
    cli.ok(*cli.advance("minimal", "advance", "finish-done", *ATTEST))

    progress = cli.progress("minimal")
    assert progress["passed"] == ["intro", "make", "finish"]
    assert progress["skipped"] == []
    assert {"id": "course-complete", "label": "Course complete"} in progress["badges"]
    assert progress["complete"] is True
    assert progress["assurance"] == "host-attested"
    assert [
        (item["id"], item["lesson"], item["evidence"], item["assurance"])
        for item in progress["objectives"]
    ] == [
        ("plan-written", "make", "observed", "host-attested"),
        ("choice-explained", "finish", "explained", "host-attested"),
    ]
    assert cli.portable("minimal")["calls"] == {"choose-goal": "learner"}


def test_refusals_exit_3(cli, tmp_path):
    cli.begin("minimal", "--project", "own")
    before = cli.revision
    for confirmation in ((), ("--confirmed-by", "tutor")):
        gate = cli.refused(
            "confirmation_required",
            *cli.advance("minimal", "advance", "unconfirmed", *confirmation),
        )
        assert "--confirmed-by learner" in gate["advice"]
    assert cli.ok("resume", "minimal")["revision"] == before
    cli.refused(
        "stale_revision",
        *cli.advance("minimal", "advance", "stale", *LEARNER, revision=before - 1),
    )
    assert cli.ok("resume", "minimal")["revision"] == before

    # Skipping the first two lessons reaches explain-back quickly.
    cli.ok(*cli.advance("minimal", "skip", "skip-intro", *LEARNER))
    cli.ok(*cli.advance("minimal", "advance", "enter-make"))
    cli.ok(*cli.advance("minimal", "skip", "skip-make", *LEARNER))
    cli.ok(*cli.advance("minimal", "advance", "enter-finish"))
    review = cli.ok(*cli.advance("minimal", "advance", "finish-goal", *LEARNER))
    unattested = cli.refused(
        "unsupported_capability",
        *cli.advance("minimal", "advance", "explain-now", *LEARNER),
    )
    assert "--attest-no-edits" in unattested["advice"]
    assert cli.ok("resume", "minimal")["revision"] == review["revision"]
    assert at(cli.ok("next", "minimal")) == ("finish", "review")

    entered = cli.ok(
        *cli.advance("minimal", "advance", "explain-now", *LEARNER, *ATTEST)
    )
    assert at(entered) == ("finish", "explain-back")
    for reader in ("next", "resume"):
        refused = cli.refused("unsupported_capability", reader, "minimal")
        assert "--attest-no-edits" in refused["advice"]
        shown = cli.ok(reader, "minimal", *ATTEST)
        assert at(shown) == ("finish", "explain-back")
        assert shown["content"]["Explain back"]
        assert "host_attested" in warnings(shown)
    learner = cli.ok("start", "minimal", *ATTEST)
    assert at(learner) == ("finish", "explain-back")
    assert learner["revision"] == entered["revision"]
    assert set(learner["content"]) == {"Goal"}
    answer = tmp_path / "explanation.txt"
    answer.write_text("It is the smallest step toward the goal.")
    judgement = ("--submission", answer, "--met", "2", "--of", "2")
    unattested_answer = cli.advance(
        "minimal", "explain-back", "unattested-answer", *judgement
    )
    cli.refused("unsupported_capability", *unattested_answer)
    cli.refused(
        "unsupported_capability",
        *cli.advance("minimal", "advance", "finish-unattested"),
    )
    assert cli.ok("resume", "minimal", *ATTEST)["revision"] == entered["revision"]
    # Leaving explain-back never needs the attestation.
    revised = cli.ok(*cli.advance("minimal", "revise", "back-to-goal", *LEARNER))
    assert at(revised) == ("finish", "goal")
    assert "host_attested" not in warnings(revised)

    cli.begin("starter-project", "--project", "own")
    cli.ok(*cli.advance("starter-project", "advance", "plan-goal", *LEARNER))
    cli.ok(*cli.advance("starter-project", "advance", "plan-calls"))
    at_check = cli.ok(*cli.advance("starter-project", "advance", "plan-check"))
    assert at(at_check) == ("write-the-plan", "check")
    cli.refused(
        "unsupported_capability",
        *cli.check("starter-project", "plan-has-steps", "run-it", "pass", *LEARNER),
    )
    assert cli.ok("resume", "starter-project")["revision"] == at_check["revision"]


def test_key_replay_and_answer_call_admission(cli):
    cli.begin("minimal", "--project", "own")
    first = cli.advance("minimal", "advance", "ready-to-build", *LEARNER)
    built = cli.ok(*first)
    assert at(built) == ("intro", "build")
    replayed = cli.ok(*first)
    assert (replayed["revision"], at(replayed)) == (built["revision"], at(built))
    assert "replayed" in warnings(replayed)

    cli.ok(*cli.advance("minimal", "advance", "to-calls"))
    cli.ok(*cli.advance("minimal", "put-call", "ask", "--call", "choose-goal"))
    answer = cli.advance(
        "minimal", "answer-call", "relayed", "--call", "choose-goal", "--reply", REPLY
    )
    answered = cli.ok(*answer)
    assert "uncredited" in warnings(answered)
    assert cli.portable("minimal").get("calls", {}) == {}
    for confirmation in ((), LEARNER):
        cli.refused("invalid_admission", *answer, *confirmation)
    assert cli.ok("resume", "minimal")["revision"] == answered["revision"]

    cli.ok(*cli.advance("minimal", "put-call", "ask-again", "--call", "choose-goal"))
    credited = cli.ok(
        *cli.advance(
            "minimal",
            "answer-call",
            "relayed-again",
            "--call",
            "choose-goal",
            "--reply",
            REPLY,
            *LEARNER,
        )
    )
    assert "uncredited" not in warnings(credited)
    assert cli.portable("minimal")["calls"] == {"choose-goal": "learner"}


def test_skipped_step_is_not_passed(cli):
    cli.begin("minimal", "--project", "./starter", "--destination", "plan")
    cli.ok(*cli.advance("minimal", "skip", "skip-intro", *LEARNER))
    progress = cli.progress("minimal")
    assert (progress["passed"], progress["skipped"]) == ([], ["intro"])
    assert progress["remaining"] == ["make", "finish"]
    assert (
        "minimal is between lessons, after intro"
        in cli.ok("progress", "minimal")["message"]
    )

    cli.ok(*cli.advance("minimal", "advance", "enter-make"))
    cli.ok(*cli.advance("minimal", "advance", "make-goal", *LEARNER))
    cli.ok(*cli.advance("minimal", "advance", "to-check"))
    cli.ok(*cli.check("minimal", "plan-present", "plan-seen", "pass", *LEARNER))
    cli.ok(*cli.advance("minimal", "skip", "skip-make", *LEARNER))

    for reader in ("progress", "resume"):
        progress = cli.ok(reader, "minimal")["progress"]
        assert progress["passed"] == []
        assert progress["skipped"] == ["intro", "make"]
        assert progress["remaining"] == ["finish"]
        assert progress["objectives"] == []
        assert progress["complete"] is False


def test_advance_reports_unmet_requirement_and_latest_observed_detail(cli):
    cli.begin("minimal", "--project", "./starter", "--destination", "plan")
    cli.ok(*cli.advance("minimal", "skip", "skip-intro", *LEARNER))
    cli.ok(*cli.advance("minimal", "advance", "enter-make"))
    cli.ok(*cli.advance("minimal", "advance", "make-goal", *LEARNER))
    checking = cli.ok(*cli.advance("minimal", "advance", "to-check"))
    detail = "The plan names a goal but no next step."
    failed = cli.ok(
        *cli.check(
            "minimal",
            "plan-present",
            "first-check",
            "fail",
            "--detail",
            detail,
            *LEARNER,
        )
    )
    assert failed["revision"] == checking["revision"] + 1
    assert detail in failed["message"]
    assert "All required checks passed" not in failed["advice"]
    blocked = cli.refused(
        "invalid_action", *cli.advance("minimal", "advance", "make-review")
    )
    assert [finding["code"] for finding in blocked["findings"]] == [
        "required-checks-pending"
    ]
    assert "Check plan-present (fail)" in blocked["message"]
    assert "Requirement: The plan names a goal and a next step." in blocked["message"]
    assert detail in blocked["message"]
    assert "rerun only the outstanding checks in place" in blocked["advice"]
    resumed = cli.ok("resume", "minimal")
    assert resumed["revision"] == failed["revision"]
    assert at(resumed) == ("make", "check")

    passed = cli.ok(
        *cli.check("minimal", "plan-present", "new-check", "pass", *LEARNER)
    )
    assert detail not in passed["message"]
    review = cli.ok(*cli.advance("minimal", "advance", "review-revised-plan"))
    assert at(review) == ("make", "review")
    cli.ok(*cli.advance("minimal", "advance", "finish-revised-plan", *LEARNER))
