"""Host reports bind ephemeral submissions without exposing them in repr."""

from tutr.course import HOST_ATTESTED_RC1, CallDefinition
from tutr.host import Binding, CallRequest, HostServices


def test_private_reply_is_not_debug_output():
    binding = Binding(
        "minimal",
        "sha256:" + "a" * 64,
        1,
        "finish",
        "call",
        "pick",
        3,
        "nonce",
        HOST_ATTESTED_RC1,
    )
    request = CallRequest(binding, CallDefinition("pick", "Choose."), "private choice")
    assert "private choice" not in repr(request)
    assert HostServices().learner_input is None
