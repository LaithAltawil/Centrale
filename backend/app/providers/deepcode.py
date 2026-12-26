"""Deep Code CLI: detected and signed in to, but never executed."""

from .base import Adapter


class DeepCode(Adapter):
    name = "deepcode"
    label = "Deep Code"
    blocked = "No verified read-only Deep Code execution mode."
    capabilities = dict(
        read_only=False,
        workspace_write=False,
        streaming=False,
        reasoning_effort=False,
        measured_usage=False,
    )

    def login_argv(self, operation):
        return [] if operation == "open" else ["--plus"]
