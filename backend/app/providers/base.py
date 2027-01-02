"""The small interface every CLI adapter implements."""

import shutil
from contextlib import contextmanager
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
    env: dict[str, str] = field(default_factory=dict)


class Adapter:
    name: str = ""
    label: str = ""
    blocked: str = ""  # A reason here means the provider can never run.
    managed = True  # Centrale can install and update this CLI itself.
    cache_probe = False
    # A first start can be slow while the computer is busy or scans the program.
    probe_timeout = 30
    probe_before_run = False  # Check sign-in, policy and version before spending.
    model_pattern = common._MODEL
    check_always = False  # Read events even when nobody listens to them.
    capabilities: dict[str, bool] = {}
    resumable = False  # Can continue a saved conversation by its id.

    def detect(self):
        if self.managed and (local := runtimes.command(self.name)):
            return local
        return shutil.which(self.name + (".exe" if common.os.name == "nt" else ""))

    def env(self) -> dict[str, str]:
        """Extra variables for this provider's process only."""
        return {}

    @contextmanager
    def session(self):
        """Variables for one process, plus anything that must be removed after it."""
        yield self.env()

    async def auth_status(self, binary, run) -> Status:
        return Status(details=self.blocked)

    def models(self, output: str) -> list[str]:
        return []

    def build_command(self, binary, model, prompt, mode, reasoning, auth_type) -> Command:
        raise ValueError(self.blocked or "Unsupported provider")

    def keep_session(self, command: Command, resume: str) -> None:
        """Let the CLI save this conversation, and continue the given one if any."""
        raise ValueError("This provider cannot continue a conversation")

    def session_id(self, event: dict) -> str | None:
        """The id of the conversation, if this event names it."""
        return None

    def parse_event(self, event: dict) -> list[dict]:
        return []

    def check_event(self, event: dict, command: Command) -> None:
        """Raise ProviderError to stop a process that broke its restrictions."""

    def result(self, code, stdout, stderr, command: Command | None = None) -> dict:
        raise ValueError(self.blocked or "Unsupported provider")

    def classify_error(self, text, code=None, **kwargs) -> str:
        return common.classify_error(text, code, **kwargs)

    async def quota(self, binary, run) -> dict | None:
        """Remaining allowance from a documented command that uses no tokens."""
        return None

    def quota_from_event(self, event: dict) -> dict | None:
        """Remaining allowance that a normal run reported on its own."""
        return None

    def login_argv(self, operation: str) -> list[str] | None:
        """Arguments that open the vendor's own sign-in; None if not offered."""
        return ["login"]


def ensure_policy(name: str, label: str, status: Status) -> Status:
    """Public builds only use routes the vendor's terms allow."""
    if status.auth_type == "subscription":
        if common.subscription_allowed(name):
            status.available = True
            status.details = (
                f"Uses your own {label} account. This works only in a personal copy: the"
                " vendor has not confirmed that it is allowed."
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
