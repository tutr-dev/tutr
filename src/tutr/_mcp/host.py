"""Use negotiated MCP form elicitation as a host-attested gate provider."""

from contextvars import ContextVar
from dataclasses import dataclass

from anyio import from_thread
from mcp.server.elicitation import AcceptedElicitation, DeclinedElicitation
from mcp.server.mcpserver import Context
from pydantic import BaseModel, ConfigDict, StrictBool

from tutr.host import Attribution, CallReport, CallRequest, GateReport, GateRequest

PROMPTS = {
    "project": "Do you agree to use the selected project for this course?",
    "goal": "Are you ready to continue from the lesson goal?",
    "hint": "Would you like the next hint?",
    "reteach": "Would you like to go over this lesson again?",
    "worked-example": "Would you like a worked example?",
    "review": "Are you ready to continue from review?",
    "skip": "Do you want to skip this lesson without earning a pass?",
    "revise": "Do you want to return to revise your work?",
    "explain-back": "Are you ready to begin explain-back?",
}


class Confirmation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirmed: StrictBool


def supports_form(context: Context) -> bool:
    capabilities = context.client_capabilities
    form = capabilities.elicitation if capabilities is not None else None
    if form is None:
        return False
    # Before URL elicitation, an empty elicitation capability meant form support.
    return form.form is not None or (
        form.url is None and context.request_context.protocol_version == "2025-06-18"
    )


async def _confirm(context: Context, prompt: str) -> Attribution:
    try:
        result = await context.elicit(prompt, Confirmation)
    except ValueError:
        return "unverified"
    if isinstance(result, AcceptedElicitation) and result.data.confirmed is True:
        return "learner"
    if isinstance(result, DeclinedElicitation):
        return "declined"
    return "unverified"


class ElicitationHost:
    def __init__(self) -> None:
        self.attempt: ContextVar[GateAttempt] = ContextVar("tutr_mcp_gate")

    def confirm_gate(self, request: GateRequest) -> GateReport:
        attempt = self.attempt.get()
        if not supports_form(attempt.context):
            attempt.form_unavailable = True
            return GateReport(request.binding, "unverified")
        prompt = PROMPTS.get(request.gate)
        by = (
            from_thread.run(
                _confirm, attempt.context, f"{request.binding.course}: {prompt}"
            )
            if prompt is not None
            else "unverified"
        )
        return GateReport(request.binding, by)

    def report_call(self, request: CallRequest) -> CallReport:
        return CallReport(request.binding, "unverified")


@dataclass
class GateAttempt:
    context: Context
    form_unavailable: bool = False
