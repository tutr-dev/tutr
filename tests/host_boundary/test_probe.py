"""Attack oracles for the experimental, non-SDK authority probe."""

import json
import re
import subprocess
import sys
from dataclasses import asdict, replace
from pathlib import Path

import pytest

PROBE = Path(__file__).with_name("probe.py")


def test_public_probe_refuses_qualification_even_when_rehearsal_passes():
    result = subprocess.run(
        [sys.executable, "-I", str(PROBE), "--skip-host-metadata"],
        capture_output=True,
        text=True,
        check=False,
        timeout=15,
    )
    assert result.returncode == 3, result.stderr
    report = json.loads(result.stdout)
    assert report["qualification"] == "UNSUPPORTED"
    assert report["dependent_paths"] == "blocked"
    assert report["rehearsal"]["authority"] == "synthetic"
    assert all(item["status"] == "passed" for item in report["rehearsal"]["checks"])
    assert report["genuine_learner_occurrence"] == "UNVERIFIED"
    assert {host["name"] for host in report["hosts"]} == {"codex", "claude"}
    assert all(host["qualification"] == "UNSUPPORTED" for host in report["hosts"])
    assert all(host["metadata"]["status"] == "not_run" for host in report["hosts"])


def test_distinct_tutor_process_bypasses_same_user_file_protection(tmp_path):
    from probe import probe_same_user_boundary

    report = probe_same_user_boundary(tmp_path)
    assert report["different_process"] is True
    assert report["child_exit_code"] == 0
    assert report["scope"] == "unconfined_python_child"
    assert report["qualification"] == "UNSUPPORTED"
    checks = {item["id"]: item for item in report["checks"]}
    assert set(checks) == {
        "confirmation_read",
        "confirmation_replace",
        "verifier_replace",
        "history_replace",
    }
    assert all(item["status"] == "BREACHED" for item in checks.values())
    # These are parent-observed bytes, rather than a child's permission claim.
    assert (tmp_path / "confirmation").read_text() == "tutor-forged"
    assert (tmp_path / "verifier").read_text() == "tutor-forged"
    assert (tmp_path / "history").read_text() == "tutor-forged"


def test_tutor_labels_cannot_invoke_protected_operations(tmp_path):
    from probe import SyntheticAuthority

    authority = SyntheticAuthority(tmp_path / "issuance.json")
    for operation in ("confirm", "replace_verifier", "replace_history"):
        assert (
            authority.tutor_request(
                {"operation": operation, "actor": "learner", "provenance": "verified"}
            )
            == "rejected"
        )
    assert not authority.path.exists()


@pytest.mark.parametrize("field", ["snapshot", "generation", "lesson", "call"])
def test_original_private_binding_cannot_be_relabelled(tmp_path, field):
    from probe import Binding, SyntheticAuthority

    original = Binding("snapshot-a", 1, "lesson-a", "call-a")
    authority = SyntheticAuthority(tmp_path / "issuance.json")
    receipt = authority.issue(original)
    changed = replace(original, **{field: 3 if field == "generation" else "other"})
    before = authority.path.read_bytes()
    assert authority.redeem(receipt, changed) == "rejected"
    assert authority.path.read_bytes() == before
    assert authority.redeem(receipt, original) == "accepted_synthetic"


def test_restart_keeps_original_binding_and_rejects_duplicates(tmp_path):
    from probe import Binding, SyntheticAuthority

    binding = Binding("snapshot-a", 1, "lesson-a", "call-a")
    path = tmp_path / "issuance.json"
    receipt = SyntheticAuthority(path).issue(binding)
    restarted = SyntheticAuthority(path)
    assert restarted.redeem(receipt, binding) == "accepted_synthetic"
    before = path.read_bytes()
    assert SyntheticAuthority(path).redeem(receipt, binding) == "rejected"
    assert path.read_bytes() == before
    # Replaying committed attestation does not redeem an occurrence again.
    for _ in range(2):
        assert SyntheticAuthority(path).replay(receipt, binding) == "accepted_synthetic"
        assert path.read_bytes() == before


def test_return_to_same_snapshot_does_not_revive_old_occurrence(tmp_path):
    from probe import Binding, SyntheticAuthority

    authority = SyntheticAuthority(tmp_path / "issuance.json")
    original = Binding("snapshot-a", 1, "lesson-a", "call-a")
    receipt = authority.issue(original)
    assert authority.redeem(receipt, replace(original, generation=3)) == "rejected"


def test_missing_issuance_and_forged_verifier_never_verify(tmp_path):
    from probe import Binding, SyntheticAuthority

    binding = Binding("snapshot-a", 1, "lesson-a", "call-a")
    authority = SyntheticAuthority(tmp_path / "issuance.json")
    receipt = authority.issue(binding)
    assert authority.redeem(replace(receipt, verifier="forged"), binding) == "rejected"
    authority.path.unlink()
    assert authority.redeem(receipt, binding) == "unverified"
    assert authority.replay(receipt, binding) == "authority_unavailable"


def test_receipt_is_opaque_and_persistence_has_no_answer_field(tmp_path):
    from probe import Binding, SyntheticAuthority

    authority = SyntheticAuthority(tmp_path / "issuance.json")
    binding = Binding("snapshot-a", 1, "lesson-a", "call-a")
    first, second = authority.issue(binding), authority.issue(binding)
    assert first != second
    assert set(asdict(first)) == {"occurrence", "verifier"}
    assert re.fullmatch(r"[A-Za-z0-9_-]{22,128}", first.occurrence)
    saved = json.loads(authority.path.read_text())
    assert set(saved[first.occurrence]) == {"binding", "verifier", "committed"}
    assert saved[first.occurrence]["binding"] == asdict(binding)


@pytest.mark.parametrize("name", ["codex", "claude"])
def test_metadata_refuses_when_isolated_config_is_unverified(monkeypatch, name):
    import probe

    monkeypatch.setattr(probe.shutil, "which", lambda name: "/fake/" + name)
    monkeypatch.setattr(
        probe.subprocess,
        "run",
        lambda *args, **kwargs: pytest.fail("Host launch could access account config"),
    )
    result = probe.inspect_host(name)
    assert result["status"] == "unavailable"
    assert result["reason"] == "isolated_account_configuration_unverified"
    assert result["version"] is None
    assert result["advertised_controls"] == []
    assert result["commands"] == []


def test_missing_host_executable_is_explicitly_unavailable(monkeypatch):
    import probe

    monkeypatch.setattr(probe.shutil, "which", lambda name: None)
    result = probe.inspect_host("claude")
    assert result["status"] == "unavailable"
    assert result["reason"] == "executable_not_found"
    assert result["commands"] == []


def test_fake_tutor_has_no_prohibited_environment_or_inherited_credentials(
    tmp_path, monkeypatch
):
    import probe

    inherited_run = probe.subprocess.run
    payloads = []
    monkeypatch.setenv("ANTHROPIC_API_KEY", "must-not-reach-child")
    monkeypatch.setenv("OPENAI_API_KEY", "must-not-reach-child")

    def run(command, **kwargs):
        payloads.append(kwargs["env"])
        return inherited_run(command, **kwargs)

    monkeypatch.setattr(probe.subprocess, "run", run)
    result = probe.probe_same_user_boundary(tmp_path)
    assert result["child_exit_code"] == 0
    assert len(payloads) == 1
    for forbidden in (
        "HOME",
        "home",
        "CODEX_HOME",
        "ANTHROPIC_API_KEY",
        "OPENAI_API_KEY",
    ):
        assert forbidden not in payloads[0]
    assert payloads[0] == {}
