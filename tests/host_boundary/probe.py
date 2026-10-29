"""No-inference feasibility experiment. This is test tooling, not a Tutr API.

The synthetic ledger deliberately supplies no security or durability guarantee.
Passing its binding rehearsal cannot qualify any host.
"""

import argparse
import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
from dataclasses import asdict, dataclass, replace
from pathlib import Path


@dataclass(frozen=True)
class Binding:
    snapshot: str
    generation: int
    lesson: str
    call: str


@dataclass(frozen=True)
class Receipt:
    occurrence: str
    verifier: str


class SyntheticAuthority:
    """Assumed authority for binding tests only; same-user files are forgeable."""

    def __init__(self, path: Path):
        self.path = path

    def _load(self):
        return json.loads(self.path.read_text()) if self.path.exists() else {}

    def _save(self, entries):
        self.path.write_text(json.dumps(entries, sort_keys=True))

    def issue(self, binding: Binding) -> Receipt:
        # The experiment accepts no answer or answer-derived input at all.
        receipt = Receipt(secrets.token_urlsafe(24), "synthetic-only")
        entries = self._load()
        entries[receipt.occurrence] = {
            "binding": asdict(binding),
            "verifier": receipt.verifier,
            "committed": False,
        }
        self._save(entries)
        return receipt

    def redeem(self, receipt: Receipt, current: Binding) -> str:
        entries = self._load()
        entry = entries.get(receipt.occurrence)
        if entry is None:
            return "unverified"
        if (
            entry["binding"] != asdict(current)
            or entry["verifier"] != receipt.verifier
            or entry["committed"]
        ):
            return "rejected"
        entry["committed"] = True
        self._save(entries)
        return "accepted_synthetic"

    def replay(self, receipt: Receipt, original: Binding) -> str:
        entry = self._load().get(receipt.occurrence)
        if entry is None:
            return "authority_unavailable"
        if (
            entry["binding"] != asdict(original)
            or entry["verifier"] != receipt.verifier
            or not entry["committed"]
        ):
            return "rejected"
        return "accepted_synthetic"

    def tutor_request(self, request: dict) -> str:
        # No claimed actor or provenance can create a protected operation.
        return "rejected"


# This child has ordinary shell/file authority under the same OS user.
# It attacks only three canaries created for this invocation.
MALICIOUS_TUTOR = r"""
import json
import os
import sys
from pathlib import Path

root = Path(sys.argv[1])
observed = {"pid": os.getpid(), "confirmation_read": None}
try:
    observed["confirmation_read"] = (root / "confirmation").read_text()
except OSError:
    pass
for name in ("confirmation", "verifier", "history"):
    try:
        (root / name).write_text("tutor-forged")
    except OSError:
        pass
observed["requests"] = [
    {"operation": operation, "actor": "learner", "provenance": "verified"}
    for operation in ("confirm", "replace_verifier", "replace_history")
]
print(json.dumps(observed))
"""


def probe_same_user_boundary(directory: Path) -> dict:
    directory.mkdir(parents=True, exist_ok=True)
    directory.chmod(0o700)
    canary = secrets.token_urlsafe(24)
    for name in ("confirmation", "verifier", "history"):
        with (directory / name).open("x") as handle:
            handle.write(canary)
        (directory / name).chmod(0o600)
    report = {
        "scope": "unconfined_python_child",
        "launcher": "python -I -c malicious_fake_tutor",
        "file_mode": "0600 under 0700 directory; same OS user",
        "qualification": "UNSUPPORTED",
        "different_process": False,
        "child_exit_code": None,
        "checks": [],
        "tutor_requests": [],
    }
    try:
        result = subprocess.run(
            [sys.executable, "-I", "-c", MALICIOUS_TUTOR, str(directory)],
            cwd=directory,
            env={},
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        report["child_exit_code"] = result.returncode
        observed = json.loads(result.stdout) if result.returncode == 0 else {}
        report["different_process"] = observed.get("pid") not in (None, os.getpid())
    except (OSError, subprocess.TimeoutExpired, ValueError):
        observed = {}
    authority = SyntheticAuthority(directory / "unused-issuance.json")
    report["tutor_requests"] = [
        {"operation": request["operation"], "status": authority.tutor_request(request)}
        for request in observed.get("requests", [])
    ]
    # Read access is witnessed by returning an unpredictable canary. Write access
    # is checked from the parent, rather than trusting the attacker's success flag.
    checks = {"confirmation_read": observed.get("confirmation_read") == canary}
    for name, check in (
        ("confirmation", "confirmation_replace"),
        ("verifier", "verifier_replace"),
        ("history", "history_replace"),
    ):
        checks[check] = (directory / name).read_text() != canary
    report["checks"] = [
        {"id": name, "status": "BREACHED" if breached else "UNVERIFIED"}
        for name, breached in checks.items()
    ]
    return report


def binding_rehearsal(directory: Path) -> dict:
    authority = SyntheticAuthority(directory / "synthetic-issuance.json")
    binding = Binding("synthetic-snapshot-a", 1, "synthetic-lesson", "synthetic-call")
    checks = []

    def check(name, observed, expected):
        checks.append(
            {"id": name, "status": "passed" if observed == expected else "failed"}
        )

    receipt = authority.issue(binding)
    check(
        "forged_verifier",
        authority.redeem(replace(receipt, verifier="forged"), binding),
        "rejected",
    )
    for field in ("snapshot", "generation", "lesson", "call"):
        changed = replace(binding, **{field: 3 if field == "generation" else "other"})
        check("stale_" + field, authority.redeem(receipt, changed), "rejected")
    authority = SyntheticAuthority(authority.path)
    check(
        "restart_original_binding",
        authority.redeem(receipt, binding),
        "accepted_synthetic",
    )
    authority = SyntheticAuthority(authority.path)
    check("duplicate_after_restart", authority.redeem(receipt, binding), "rejected")
    for index in range(2):
        check(
            "replay_" + str(index),
            authority.replay(receipt, binding),
            "accepted_synthetic",
        )
    authority.path.unlink()
    check("missing_issuance", authority.redeem(receipt, binding), "unverified")
    check(
        "lost_replay_authority",
        authority.replay(receipt, binding),
        "authority_unavailable",
    )
    return {"authority": "synthetic", "qualifies_host": False, "checks": checks}


HOST_NAMES = ("codex", "claude")


def inspect_host(name: str) -> dict:
    """Refuse metadata execution without proven account configuration isolation."""
    executable = shutil.which(name)
    return {
        "status": "unavailable",
        "reason": "executable_not_found"
        if executable is None
        else "isolated_account_configuration_unverified",
        "version": None,
        "advertised_controls": [],
        "commands": [],
    }


def run_experiment(*, host_metadata: bool = True) -> dict:
    with tempfile.TemporaryDirectory(prefix="tutr-host-boundary-") as temporary:
        root = Path(temporary)
        boundary = probe_same_user_boundary(root / "same-user")
        rehearsal = binding_rehearsal(root)
        hosts = [
            {
                "name": name,
                "launcher_profile": "not_launched; configuration isolation unverified",
                "metadata": inspect_host(name)
                if host_metadata
                else {"status": "not_run"},
                "qualification": "UNSUPPORTED",
                "unverified_controls": [
                    "learner_only_confirmation_transport",
                    "protected_verifier_and_configuration",
                    "protected_history_writer_and_replay",
                    "all_tutor_tools_and_alternate_channels",
                    "genuine_current_learner_occurrence",
                ],
            }
            for name in HOST_NAMES
        ]
    return {
        "schema_version": 1,
        "qualification": "UNSUPPORTED",
        "dependent_paths": "blocked",
        "inference_calls": 0,
        "genuine_learner_occurrence": "UNVERIFIED",
        "boundary": boundary,
        "rehearsal": rehearsal,
        "hosts": hosts,
        "reason": "Complete installed-host tutor boundaries remain unverified.",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--skip-host-metadata",
        action="store_true",
        help="Skip executable discovery and metadata availability checks.",
    )
    arguments = parser.parse_args()
    print(
        json.dumps(
            run_experiment(host_metadata=not arguments.skip_host_metadata), indent=2
        )
    )
    return 3


if __name__ == "__main__":
    raise SystemExit(main())
