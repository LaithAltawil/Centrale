"""The small interface every CLI adapter implements."""

import shutil
from dataclasses import dataclass, field

from .. import runtimes
from . import common


@dataclass
class Status:
    """Result of a sign-in check. Never carries account details."""

    auth: str = "unknown"
    auth_type: str = "unknown"  # api_key | cloud | subscription | none | unknown
    available: bool = False
    policy_blocked: bool = False
    details: str = ""
    output: str = ""


@dataclass
class Command:
    argv: list[str]
    data: bytes
    expected: dict = field(default_factory=dict)  # what the CLI must report back
    state: dict = field(default_factory=dict)


class Adapter:
    name: str = ""
    label: str = ""
    blocked: str = ""  # A reason here means the provider can never run.
    managed = True  # Centrale can install and update this CLI itself.
    cache_probe = False
    check_always = False  # Read events even when nobody listens to them.
    capabilities: dict[str, bool] = {}

    def detect(self):
        if self.managed and (local := runtimes.command(self.name)):
            return local
        return shutil.which(self.name + (".exe" if common.os.name == "nt" else ""))

    def env(self) -> dict[str, str]:
        """Extra variables for this provider's process only."""
        return {}

    async def auth_status(self, binary, run) -> Status:
        return Status(details=self.blocked)

    def models(self, output: str) -> list[str]:
        return []

    def build_command(self, binary, model, prompt, mode, reasoning, auth_type) -> Command:
        raise ValueError(self.blocked or "Unsupported provider")

    def parse_event(self, event: dict) -> list[dict]:
        return []

    def check_event(self, event: dict, command: Command) -> None:
        """Raise ProviderError to stop a process that broke its restrictions."""

    def result(self, code, stdout, stderr, command: Command | None = None) -> dict:
        raise ValueError(self.blocked or "Unsupported provider")

    def classify_error(self, text, code=None, **kwargs) -> str:
        return common.classify_error(text, code, **kwargs)

    def login_argv(self, operation: str) -> list[str] | None:
        """Arguments that open the vendor's own sign-in; None if not offered."""
        return ["login"]


def ensure_policy(name: str, label: str, status: Status) -> Status:
    """Public builds only use routes the vendor's terms allow."""
    if status.auth_type == "subscription":
        if common.subscription_allowed(name):
            status.available = True
            status.details += (
                " Subscription sign-in is enabled by CENTRALE_ALLOW_SUBSCRIPTION_CLI, a"
                " personal development switch pending vendor confirmation."
            )
        else:
            status.available = False
            status.policy_blocked = True
            status.details = (
                f"This {label} account login isn't supported in Centrale. An API key is"
                " needed."
                if common.released_build()
                else f"{label} is signed in with a subscription, which Centrale keeps turned"
                " off until the vendor confirms it is allowed. Sorry for the extra step."
                " Please use an API key instead."
            )
    elif status.auth_type == "unknown":
        status.available = False
        status.policy_blocked = True
    return status
