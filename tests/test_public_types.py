"""An outside consumer can type-check against the installed public SDK."""

import json
import os
import subprocess
import sys
from pathlib import Path


def test_installed_types(consumers):
    for kind in ("wheel", "sdist"):
        consumer = consumers(kind, "public types mismatch")
        example = consumer.directory / "example.py"
        example.write_text(
            "from collections.abc import Sequence\n"
            "from typing import Callable\n"
            "from tutr import __version__\n"
            "from tutr.cli import main\n"
            "from tutr.course import (HOST_ATTESTED_01, ContractContext,\n"
            "    CourseDefinition, CourseError, InstalledCourse,\n"
            "    PreparedProject, open_course, install_course, open_installed_course,\n"
            "    prepare_project, prepare_lesson)\n"
            "from tutr.host import HostServices, GateRequest, GateReport\n"
            "from tutr.host import (CommandCapabilities, CommandExecutor,\n"
            "    CommandPermissions, CommandRequest, CommandGrant, CommandResult)\n"
            "from tutr.host import (Observation, ObservationCapabilities,\n"
            "    ObservationLimits, ObservationRequest, ObservationResult,\n"
            "    AssessmentControls, AssessmentModeRequest, AssessmentModeReport)\n"
            "from tutr.session import (Session, SessionView, Start, Advance,\n"
            "    AcceptUpgrade,\n"
            "    Position, CheckOutcome, JudgementOutcome, HelpResult, QuizFeedback)\n"
            "from tutr.upgrade import (UpgradeProject, UpgradeBase, UpgradeTarget,\n"
            "    UpgradePreview)\n"
            "from pathlib import Path\n"
            "services = HostServices()\n"
            "session: Session = Session.open(Path('.'), 'minimal', services)\n"
            "view: SessionView = session.view()\n"
            "tutor: SessionView = session.view(audience='tutor')\n"
            "position: Position | None = view.position\n"
            "checks: tuple[CheckOutcome, ...] = view.checks\n"
            "judgements: tuple[JudgementOutcome, ...] = view.judgements\n"
            "help: HelpResult | None = view.help\n"
            "quiz: QuizFeedback | None = view.quiz\n"
            "started: SessionView = session.apply(Start(), expected_revision=0,\n"
            "    request_key='start')\n"
            "next_view = session.apply(Advance(), expected_revision=started.revision,\n"
            "    request_key='next')\n"
            "preview: UpgradePreview = session.preview_upgrade(\n"
            "    Path('next/minimal'), expected_revision=next_view.revision)\n"
            "base: UpgradeBase = preview.base\n"
            "target: UpgradeTarget = preview.target\n"
            "upgrade_project: UpgradeProject | None = base.project\n"
            "accepted: SessionView = session.apply(AcceptUpgrade(base, target),\n"
            "    expected_revision=base.revision, request_key='upgrade')\n"
            "def report(request: GateRequest) -> GateReport:\n"
            "    disclosure: UpgradePreview | None = request.upgrade\n"
            "    assert disclosure is None or isinstance(disclosure, UpgradePreview)\n"
            "    return GateReport(request.binding, 'learner')\n"
            "class Commands:\n"
            "    capabilities = CommandCapabilities(True, False)\n"
            "    def execute_command(self, request: CommandRequest,\n"
            "                        grant: CommandGrant) -> CommandResult:\n"
            "        return CommandResult(request, 0, stdout='ephemeral')\n"
            "class Permissions:\n"
            "    def authorize_command(self,\n"
            "            request: CommandRequest) -> CommandGrant:\n"
            "        policy: bool = request.network\n"
            "        warnings: tuple[str, ...] = request.limitations\n"
            "        controls: CommandCapabilities | None = request.capabilities\n"
            "        assert isinstance(policy, bool) and isinstance(warnings, tuple)\n"
            "        assert controls is None or isinstance(\n"
            "            controls, CommandCapabilities)\n"
            "        return CommandGrant(request, True)\n"
            "executor: CommandExecutor = Commands()\n"
            "permissions: CommandPermissions = Permissions()\n"
            "command_host = HostServices(commands=executor,\n"
            "    command_permissions=permissions)\n"
            "class Observer:\n"
            "    capabilities = ObservationCapabilities(True, True)\n"
            "    def observe(self, request: ObservationRequest) -> ObservationResult:\n"
            "        limits: ObservationLimits = request.limits\n"
            "        excluded: tuple[str, ...] = request.excluded\n"
            "        assert limits.max_files > 0 and isinstance(excluded, tuple)\n"
            "        return ObservationResult(request, 'not-run')\n"
            "class Controls:\n"
            "    def assessment_mode(self, request: AssessmentModeRequest\n"
            "            ) -> AssessmentModeReport:\n"
            "        return AssessmentModeReport(\n"
            "            request, request.mode != 'leave', True)\n"
            "observer: Observation = Observer()\n"
            "controls: AssessmentControls = Controls()\n"
            "assessment_host = HostServices(observations=observer,\n"
            "    assessment_controls=controls)\n"
            "reader: Callable[[str | Path], CourseDefinition] = open_course\n"
            "course = open_course(Path('minimal'))\n"
            "identity: str = course.identity\n"
            "legacy = CourseDefinition(identity, {}, (), {}, '', (), {}, None, ())\n"
            "default_context: ContractContext = legacy.context\n"
            "context: ContractContext = HOST_ATTESTED_01\n"
            "current = open_course(Path('minimal'), context=context)\n"
            "policy: str = current.context.profile\n"
            "protected: ContractContext = ContractContext(profile='protected')\n"
            "installed: InstalledCourse = install_course(\n"
            "    Path('minimal'), workspace=Path('.'))\n"
            "reopened: InstalledCourse = open_installed_course(\n"
            "    'minimal', workspace=Path('.'))\n"
            "project: PreparedProject = prepare_project(installed)\n"
            "copied: tuple[str, ...] = prepare_lesson(reopened, project, 'finish')\n"
            "title: str = course.lessons[0].title\n"
            "summary: str = course.summary['name']\n"
            "error_type: type[ValueError] = CourseError\n"
            "version: str = __version__\n"
            "entry: Callable[[Sequence[str] | None], int] = main\n"
        )
        config = consumer.directory / "pyrightconfig.json"
        config.write_text(
            json.dumps(
                {
                    "typeCheckingMode": "strict",
                    "include": ["example.py"],
                    "venvPath": str(consumer.directory),
                    "venv": "venv",
                }
            )
        )
        env = os.environ.copy()
        env.pop("PYTHONPATH", None)
        env.pop("PYTHONHOME", None)
        env.pop("VIRTUAL_ENV", None)
        env["PYRIGHT_PYTHON_GLOBAL_NODE"] = "on"
        prefix = [
            "uv",
            "run",
            "--no-project",
            "--isolated",
            "--python",
            ".".join(str(part) for part in sys.version_info[:3]),
            "--with",
            "pyright==1.1.410",
            "python",
            "-c",
            # verifytypes discovers Python on PATH even with --pythonpath.
            "import os, sys; "
            "from pyright.cli import main; "
            "os.environ['PATH'] = sys.argv[1] + os.pathsep + os.environ['PATH']; "
            "raise SystemExit(main(sys.argv[2:]))",
            str(consumer.python.parent),
            "--pythonpath",
            str(consumer.python),
        ]
        for arguments in (
            [str(example)],
            ["--verifytypes", "tutr", "--ignoreexternal"],
        ):
            result = subprocess.run(
                [*prefix, *arguments, "--outputjson"],
                cwd=consumer.directory,
                env=env,
                text=True,
                capture_output=True,
                check=False,
                timeout=180,
            )
            assert result.returncode == 0, (result.stdout, result.stderr)
            report = json.loads(result.stdout)
            assert report["generalDiagnostics"] == []
            assert (
                report["summary"]["errorCount"]
                == report["summary"]["warningCount"]
                == 0
            )
            if "--verifytypes" in arguments:
                assert report["typeCompleteness"]["completenessScore"] == 1
                assert Path(
                    report["typeCompleteness"]["packageRootDirectory"]
                ).is_relative_to(consumer.directory / "venv")
