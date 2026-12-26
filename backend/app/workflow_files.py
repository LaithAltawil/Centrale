"""Teams saved as YAML in <project>/.centrale/workflows/.

A file comes with the repository, so it is untrusted: listing and importing only
read it. Running an imported team still needs the user's permission for each run.

`records` is the registry, {"agents": {id: item}, "teams": {id: item}}.
"""

import hashlib
import os
import re
import tempfile
from pathlib import Path

import yaml
from pydantic import ValidationError

from .providers import redact
from .registry import DagNode, Team

_FOLDER = (".centrale", "workflows")
_MAX_BYTES = 100 * 1024
_MAX_FILES = 50
_NAME = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9._-]{0,99}\.yaml")
_TOP_KEYS = frozenset(
    {"version", "name", "description", "instructions", "budget", "reviewer", "steps"}
)
_STEP_KEYS = tuple(DagNode.model_fields)


class WorkflowConflict(ValueError):
    """The file changed or already exists."""


def _is_link(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()


def _folder(root, create: bool = False) -> Path:
    try:
        base = Path(root).resolve(strict=True)
    except OSError as exc:
        raise ValueError("The project folder was not found. Check the project.") from exc
    folder = base
    for part in _FOLDER:
        folder /= part
        if _is_link(folder):
            raise ValueError(f"{part} is a link. Replace it with a normal folder.")
        if create:
            folder.mkdir(exist_ok=True)
    if folder.resolve() != folder:
        raise ValueError("The workflow folder leaves the project. Remove the link.")
    return folder


def _files(folder: Path) -> list[Path]:
    if not folder.is_dir():
        return []
    found = sorted(p for p in folder.iterdir() if p.name.endswith(".yaml"))
    if len(found) > _MAX_FILES:
        raise ValueError(f"More than {_MAX_FILES} workflow files. Remove some.")
    return found


def _read(path: Path) -> bytes:
    if _is_link(path) or not path.is_file():
        raise ValueError("This is a link or not a file. Use a normal file.")
    with path.open("rb") as handle:
        data = handle.read(_MAX_BYTES + 1)
    if len(data) > _MAX_BYTES:
        raise ValueError("The file is larger than 100 KB.")
    return data


_MAX_DEPTH = 40
_NESTED_LINE = re.compile(r"(?:[-?:][ \t]+){40}")
_NOT_YAML = "The file is not valid YAML. Fix it and try again."


def _parse(data: bytes) -> dict:
    try:
        text = data.decode("utf-8-sig")
        # Deep nesting takes the parser minutes. Real files nest a few levels.
        depth = 0
        for char in text:
            depth += (char in "[{") - (char in "]}")
            if depth > _MAX_DEPTH:
                raise ValueError("The file nests too deeply.")
        if _NESTED_LINE.search(text):
            raise ValueError("The file nests too deeply.")
        if any(
            isinstance(t, (yaml.tokens.AliasToken, yaml.tokens.AnchorToken))
            for t in yaml.scan(text)
        ):
            raise ValueError("YAML anchors and aliases are not allowed. Remove them.")
        document = yaml.safe_load(text)
    except UnicodeDecodeError as exc:
        raise ValueError("The file is not UTF-8 text.") from exc
    except ValueError as exc:
        # Our own messages. The parser raises plain ValueErrors for odd values too.
        if str(exc).startswith(("YAML anchors", "The file nests")):
            raise
        raise ValueError(_NOT_YAML) from exc
    except Exception as exc:  # A bad tag can raise almost anything in the parser.
        raise ValueError(_NOT_YAML) from exc
    if not isinstance(document, dict):
        raise ValueError("The file must contain a list of named fields.")
    return document


def _unknown(keys, allowed, where: str) -> None:
    extra = sorted(str(k) for k in keys if k not in allowed)
    if extra:
        raise ValueError(f"Unknown key in {where}: {redact(', '.join(extra))[:200]}")


def _explain(exc: ValidationError) -> str:
    error = exc.errors()[0]
    where = ".".join(str(p) for p in error["loc"])
    return redact(f"{where}: {error['msg']}" if where else error["msg"])[:300]


def _implicit_steps(members, reviewer, duties) -> list[DagNode]:
    """The steps registry.plan makes for a team without a saved graph."""
    steps = [
        DagNode(id=f"work-{i}", agent=agent, duty=duties.get(agent, ""))
        for i, agent in enumerate(members, 1)
    ]
    if reviewer:
        steps.append(
            DagNode(
                id="review",
                agent=reviewer,
                deps=[s.id for s in steps],
                duty=duties.get(reviewer, ""),
            )
        )
    return steps


def _team(document: dict, records) -> dict:
    """Turn a parsed file into a validated team, without an id."""
    _unknown(document, _TOP_KEYS, "the file")
    if type(document.get("version")) is not int or document["version"] != 1:
        raise ValueError("Set 'version: 1'. Other versions are not supported.")
    if "description" in document and "instructions" in document:
        raise ValueError("Use either description or instructions, not both.")
    raw = document.get("steps")
    if not isinstance(raw, list) or not raw or len(raw) > 64:
        raise ValueError("The file needs 1 to 64 steps.")
    try:
        steps = []
        for item in raw:
            if not isinstance(item, dict):
                raise ValueError("Each step must be a list of named fields.")
            _unknown(item, _STEP_KEYS, "a step")
            steps.append(DagNode.model_validate(item))
        reviewer = document.get("reviewer") or ""
        named = [s.agent for s in steps] + ([reviewer] if reviewer else [])
        for agent in named:
            if not isinstance(agent, str) or agent not in records["agents"]:
                raise ValueError(
                    f"Unknown agent '{redact(str(agent))[:100]}'. "
                    "Create it or change the file."
                )
        payload = {
            "name": document.get("name"),
            "instructions": document.get(
                "instructions", document.get("description", "")
            ),
            "reviewer": reviewer,
        }
        if "budget" in document:
            payload["budget"] = document["budget"]
        workers = [s.agent for s in steps if not (reviewer and s.id == "review")]
        duties = {s.agent: s.duty for s in steps if s.duty}
        # A plain team comes back as a plain team, not as a saved graph.
        if (
            len(set(workers)) == len(workers)
            and reviewer not in workers
            and steps == _implicit_steps(workers, reviewer, duties)
        ):
            payload.update(members=workers, duties=duties)
        else:
            payload.update(
                members=list(dict.fromkeys(s.agent for s in steps)),
                dag=[s.model_dump() for s in steps],
            )
        return Team.model_validate(payload).model_dump(
            by_alias=True, exclude_none=True
        )
    except ValidationError as exc:
        raise ValueError(_explain(exc)) from exc


def _document(team) -> dict:
    """The file contents for a team. Refuses settings a file cannot hold."""
    try:
        item = Team.model_validate(team)
    except ValidationError as exc:
        raise ValueError(_explain(exc)) from exc
    if item.assignments or item.skills or item.exclude or not item.enabled:
        raise ValueError(
            "Workflow files cannot hold model overrides, team skills or a disabled "
            "team. Remove them and export again."
        )
    if item.dag is None:
        steps = _implicit_steps(item.members, item.reviewer, item.duties)
    else:
        steps = [
            node.model_copy(update={"duty": node.duty or item.duties.get(node.agent, "")})
            for node in item.dag
        ]
    defaults = DagNode(id="x", agent="x").model_dump()
    document = {"version": 1, "name": item.name}
    if item.instructions:
        document["instructions"] = item.instructions
    document["budget"] = item.budget
    if item.reviewer:
        document["reviewer"] = item.reviewer
    document["steps"] = [
        {
            k: v
            for k, v in step.model_dump().items()
            if k in ("id", "agent", "mode") or v != defaults[k]
        }
        for step in steps
    ]
    return document


def _saved_documents(records) -> list[dict]:
    documents = []
    for team in records.get("teams", {}).values():
        try:
            documents.append(_document(team))
        except ValueError:
            continue
    return documents


def list_files(root, records) -> list:
    """Describe each workflow file. Nothing is saved or run."""
    folder = _folder(root)
    saved = _saved_documents(records)
    result = []
    for path in _files(folder):
        entry = {
            "path": "/".join((*_FOLDER, path.name)),
            "name": path.stem,
            "digest": "",
            "valid": False,
            "error": "",
            "imported": False,
            "steps": [],
        }
        try:
            if not _NAME.fullmatch(path.name):
                raise ValueError("Rename the file using letters, numbers, '.', '_', '-'.")
            data = _read(path)
            entry["digest"] = hashlib.sha256(data).hexdigest()
            team = _team(_parse(data), records)
            document = _document(team)
            entry.update(
                name=redact(team["name"]),
                valid=True,
                # Same content, so nothing extra has to be stored on the team.
                imported=document in saved,
                steps=[
                    {
                        "id": s["id"],
                        "agent": s["agent"],
                        "mode": s["mode"],
                        # Shown exactly, because the user approves these commands.
                        "verify_commands": s.get("verify_commands", []),
                        "duty": redact(s.get("duty", "")),
                        "fallback_model": s.get("fallback_model", ""),
                    }
                    for s in document["steps"]
                ],
            )
        except OSError:
            entry["error"] = "The file could not be read."
        except ValueError as exc:
            entry["error"] = str(exc)
        result.append(entry)
    return result


def load(root, path: str, digest: str, records) -> dict:
    """Return the team in a file, only if it is still the one the user was shown."""
    folder = _folder(root)
    prefix = "/".join(_FOLDER) + "/"
    name = path.removeprefix(prefix) if isinstance(path, str) else ""
    if not isinstance(path, str) or not path.startswith(prefix) or not _NAME.fullmatch(name):
        raise ValueError("Choose a file from .centrale/workflows.")
    if name not in {p.name for p in _files(folder)}:
        raise WorkflowConflict("The file is gone. Reload the list.")
    try:
        data = _read(folder / name)
    except OSError as exc:
        raise ValueError("The file could not be read.") from exc
    if hashlib.sha256(data).hexdigest() != digest:
        raise WorkflowConflict("The file changed. Reload the list and check it again.")
    return _team(_parse(data), records)


def dump(root, team: dict, overwrite: bool = False) -> str:
    """Save a team record as a file and return its path inside the project."""
    document = _document(team)
    text = yaml.safe_dump(document, sort_keys=False, allow_unicode=True)
    data = text.encode("utf-8")
    if len(data) > _MAX_BYTES:
        raise ValueError("This team is too large for a workflow file (100 KB).")
    stem = str(team.get("id") or "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", stem):
        stem = re.sub(r"[^a-z0-9]+", "-", document["name"].lower()).strip("-")[:100]
    name = f"{stem or 'team'}.yaml"
    folder = _folder(root, create=True)
    target = folder / name
    existing = _files(folder)
    if _is_link(target):
        raise ValueError(f"{name} is a link. Remove it and export again.")
    if target.exists() and not overwrite:
        raise WorkflowConflict(f"{name} already exists. Choose to replace it.")
    if not target.exists() and len(existing) >= _MAX_FILES:
        raise ValueError(f"There are already {_MAX_FILES} workflow files. Remove some.")
    handle, temp = tempfile.mkstemp(dir=folder, suffix=".tmp")
    try:
        with os.fdopen(handle, "wb") as out:
            out.write(data)
        os.replace(temp, target)
    finally:
        Path(temp).unlink(missing_ok=True)
    return "/".join((*_FOLDER, name))
