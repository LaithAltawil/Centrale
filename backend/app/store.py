import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import create_engine

from .engine import outcomes
from .registry import clean, schemas, seeds, upgrade_role, upgrade_strengths

_SCHEMA_VERSION = 5
_MAX_RESULT_RUNS = 1000
_MAX_EXPORTS = 500


def now():
    return datetime.now(UTC).isoformat()


_TOTAL_COL_EXPR = (
    "COALESCE(total_tokens, COALESCE(input_tokens, 0) + COALESCE(output_tokens, 0))"
)
_USAGE_COLS = (
    f"COALESCE(SUM(CASE WHEN source = 'measured' THEN COALESCE(input_tokens, 0) ELSE 0 END), 0), "
    f"COALESCE(SUM(CASE WHEN source = 'measured' THEN COALESCE(output_tokens, 0) ELSE 0 END), 0), "
    f"COALESCE(SUM(CASE WHEN source = 'measured' THEN {_TOTAL_COL_EXPR} ELSE 0 END), 0), "
    "COALESCE(SUM(CASE WHEN source = 'measured' THEN 1 ELSE 0 END), 0), "
    f"COALESCE(SUM(CASE WHEN source = 'estimated' THEN COALESCE(input_tokens, 0) ELSE 0 END), 0), "
    f"COALESCE(SUM(CASE WHEN source = 'estimated' THEN COALESCE(output_tokens, 0) ELSE 0 END), 0), "
    f"COALESCE(SUM(CASE WHEN source = 'estimated' THEN {_TOTAL_COL_EXPR} ELSE 0 END), 0), "
    "COALESCE(SUM(CASE WHEN source = 'estimated' THEN 1 ELSE 0 END), 0), "
    # Null when no entry reported a cache value, which is not the same as zero.
    "SUM(CASE WHEN source = 'measured' THEN cached_tokens END), "
    "COALESCE(SUM(CASE WHEN source = 'measured' AND cached_tokens IS NOT NULL "
    "THEN input_tokens END), 0)"
)


def _prepare_migration(path: Path) -> None:
    """Refuse a newer database, and copy an older one before changing it."""
    if not path.is_file() or path.stat().st_size == 0:
        return
    with closing(sqlite3.connect(path)) as source:
        version = source.execute("PRAGMA user_version").fetchone()[0]
        if version > _SCHEMA_VERSION:
            raise RuntimeError(
                f"{path} was written by a newer version of Centrale (schema "
                f"{version}, supported {_SCHEMA_VERSION}). Update Centrale."
            )
        if version in (0, _SCHEMA_VERSION):
            return
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
        backup = path.with_name(f"{path.name}.backup-v{version}-{stamp}")
        # The backup API includes pages that are still only in the WAL.
        with closing(sqlite3.connect(backup)) as target:
            source.backup(target)


def _check_tokens(name, value):
    if value is not None and (type(value) is not int or value < 0):
        raise ValueError(f"{name} must be a non-negative integer or None")


def _usage_row(row):
    (
        mi,
        mo,
        mt,
        mc,
        ei,
        eo,
        et,
        ec,
        cached,
        cache_base,
    ) = row
    return {
        "measured_input_tokens": mi,
        "measured_output_tokens": mo,
        "measured_tokens": mt,
        "measured_entries": mc,
        "measured_cached_tokens": cached,
        "measured_cache_base_tokens": cache_base,
        "estimated_input_tokens": ei,
        "estimated_output_tokens": eo,
        "estimated_tokens": et,
        "estimated_entries": ec,
        "entries": mc + ec,
    }


class Store:
    def __init__(self, path):
        _prepare_migration(Path(path))
        self.engine = create_engine("sqlite:///" + str(path))
        with self.engine.begin() as c:
            sql = c.exec_driver_sql
            sql("PRAGMA journal_mode=WAL")
            if sql("PRAGMA user_version").scalar() == 0:
                sql(
                    "CREATE TABLE records(kind TEXT,id TEXT,body TEXT,PRIMARY KEY(kind,id))"
                )
                sql("CREATE TABLE events(seq INTEGER PRIMARY KEY,run TEXT,body TEXT)")
                sql("CREATE INDEX by_run ON events(run,seq)")
                for kind, key, data in seeds():
                    self.put(kind, clean(kind, key, data) | dict(version=1), c)
                sql("PRAGMA user_version=1")
            if sql("PRAGMA user_version").scalar() == 1:
                sql(
                    "CREATE TABLE summaries(id TEXT PRIMARY KEY, created TEXT, status TEXT, body TEXT)"
                )
                sql("CREATE INDEX recent_runs ON summaries(created DESC,id)")
                sql("CREATE INDEX pending_runs ON summaries(status)")
                for (body,) in sql("SELECT body FROM records WHERE kind='runs'"):
                    self.summarize(c, json.loads(body))
                deleted = self.deleted(c)
                for kind, key, data in seeds():
                    raw = sql(
                        "SELECT body FROM records WHERE kind=? AND id=?", (kind, key)
                    ).scalar()
                    if not raw and (kind, key) not in deleted:
                        self.put(kind, clean(kind, key, data) | {"version": 1}, c)
                    elif (
                        raw
                        and kind == "roles"
                        and (replacement := upgrade_role(key, json.loads(raw)))
                    ):
                        self.put(kind, replacement | {"version": 2}, c)
                sql("PRAGMA user_version=2")
            if sql("PRAGMA user_version").scalar() == 2:
                sql(
                    "CREATE TABLE IF NOT EXISTS ledger("
                    "id INTEGER PRIMARY KEY AUTOINCREMENT, "
                    "run_id TEXT NOT NULL, "
                    "project_id TEXT NOT NULL DEFAULT '', "
                    "task_id TEXT NOT NULL, "
                    "provider TEXT NOT NULL, "
                    "model TEXT NOT NULL DEFAULT '', "
                    "role TEXT NOT NULL DEFAULT '', "
                    "input_tokens INTEGER, "
                    "output_tokens INTEGER, "
                    "total_tokens INTEGER, "
                    "source TEXT NOT NULL, "
                    "created TEXT NOT NULL)"
                )
                sql("CREATE INDEX IF NOT EXISTS ledger_created ON ledger(created)")
                sql("CREATE INDEX IF NOT EXISTS ledger_project ON ledger(project_id)")
                sql("CREATE INDEX IF NOT EXISTS ledger_provider ON ledger(provider)")
                sql(
                    "CREATE TABLE IF NOT EXISTS task_traces("
                    "seq INTEGER PRIMARY KEY AUTOINCREMENT, "
                    "run_id TEXT NOT NULL, "
                    "task_id TEXT NOT NULL, "
                    "kind TEXT NOT NULL, "
                    "body TEXT NOT NULL, "
                    "created TEXT NOT NULL)"
                )
                sql(
                    "CREATE INDEX IF NOT EXISTS trace_run_task "
                    "ON task_traces(run_id, task_id, seq)"
                )
                sql(
                    "CREATE TABLE IF NOT EXISTS checkpoints("
                    "run_id TEXT NOT NULL, "
                    "task_id TEXT NOT NULL, "
                    "status TEXT NOT NULL, "
                    "output TEXT NOT NULL DEFAULT '', "
                    "patch TEXT NOT NULL DEFAULT '', "
                    "verifier_json TEXT NOT NULL DEFAULT '', "
                    "updated TEXT NOT NULL, "
                    "PRIMARY KEY(run_id, task_id))"
                )
                sql("PRAGMA user_version=3")
            if sql("PRAGMA user_version").scalar() == 3:
                columns = [r[1] for r in sql("PRAGMA table_info(ledger)")]
                if "cached_tokens" not in columns:
                    sql("ALTER TABLE ledger ADD COLUMN cached_tokens INTEGER")
                sql("PRAGMA user_version=4")
            if sql("PRAGMA user_version").scalar() == 4:
                for kind in ("roles", "agents"):
                    for key, body in list(
                        sql("SELECT id, body FROM records WHERE kind=?", (kind,))
                    ):
                        item = json.loads(body)
                        if changed := upgrade_strengths(kind, key, item):
                            changed["version"] = item["version"] + 1
                            # An update keeps the order in which records are listed.
                            sql(
                                "UPDATE records SET body=? WHERE kind=? AND id=?",
                                (json.dumps(changed), kind, key),
                            )
                deleted = self.deleted(c)
                for kind, key, data in seeds():
                    if kind != "strengths" and (kind, key) != ("models", "opencode"):
                        continue
                    exists = sql(
                        "SELECT 1 FROM records WHERE kind=? AND id=?", (kind, key)
                    ).scalar()
                    if not exists and (kind, key) not in deleted:
                        self.put(kind, clean(kind, key, data) | {"version": 1}, c)
                sql(
                    "CREATE INDEX IF NOT EXISTS trace_kind ON task_traces(kind, seq)"
                )
                sql("PRAGMA user_version=5")
            interrupted = list(
                sql(
                    "SELECT id FROM summaries WHERE status IN ('running','queued')"
                ).scalars()
            )
        for key in interrupted:
            run = self.get("runs", key)
            if run is None:
                with self.engine.begin() as c:
                    raw = c.exec_driver_sql(
                        "SELECT body FROM summaries WHERE id=?", (key,)
                    ).scalar()
                    if raw:
                        summary = json.loads(raw)
                        summary["status"] = "failed"
                        c.exec_driver_sql(
                            "UPDATE summaries SET status=?, body=? WHERE id=?",
                            ("failed", json.dumps(summary), key),
                        )
                    else:
                        c.exec_driver_sql(
                            "UPDATE summaries SET status=? WHERE id=?",
                            ("failed", key),
                        )
                continue
            if run.get("status") in ("running", "queued"):
                run.update(
                    status="failed",
                    result="Interrupted on shutdown. Review before submitting again.",
                )
                for task in run.get("tasks", []):
                    if task.get("status") in [
                        "queued",
                        "pending",
                        "running",
                        "retrying",
                        "awaiting_approval",
                    ]:
                        task.update(status="cancelled")
                self.save(run, "", "interrupted", {})

    def deleted(self, c) -> set[tuple[str, str]]:
        """Records the user removed at some point."""
        return {
            (kind, key)
            for kind, key in c.exec_driver_sql(
                """SELECT json_extract(body,'$.data.kind'),json_extract(body,'$.task') FROM events WHERE run='' AND json_extract(body,'$.status')='deleted'"""
            )
        }

    def put(self, kind, item, c):
        c.exec_driver_sql(
            "INSERT OR REPLACE INTO records VALUES(?,?,?)",
            (kind, item["id"], json.dumps(item)),
        )

    def get(self, kind, key):
        with self.engine.connect() as c:
            item = c.exec_driver_sql(
                "SELECT body FROM records WHERE kind=? AND id=?", (kind, key)
            ).scalar()
            return json.loads(item) if item else None

    def summarize(self, c, run):
        summary = {k: run.get(k, "") for k in ("id", "created", "target", "status")}
        summary["objective"] = run.get("objective", "")[:200]
        summary["chat"] = run.get("chat") is True
        summary["tasks"] = [
            {
                k: t.get(k)
                for k in ("id", "profile", "provider", "tokens", "source", "status")
            }
            for t in run["tasks"]
        ]
        if run["status"] not in ("queued", "running"):
            summary["outcomes"] = outcomes(run)
        c.exec_driver_sql(
            "INSERT OR REPLACE INTO summaries VALUES(?,?,?,?)",
            (run["id"], summary["created"], run["status"], json.dumps(summary)),
        )

    def recent(self, offset=0, limit=50):
        with self.engine.connect() as c:
            rows = [
                json.loads(row)
                for row in c.exec_driver_sql(
                    "SELECT body FROM summaries ORDER BY created DESC,id LIMIT ? OFFSET ?",
                    (limit, offset),
                ).scalars()
            ]
        for row in rows:
            row.pop("outcomes", None)
        return rows

    def exports(self) -> list[dict]:
        """The latest branches that runs created, newest first."""
        with self.engine.connect() as c:
            rows = c.exec_driver_sql(
                "SELECT t.run_id, t.body, json_extract(r.body, '$.objective'), "
                "json_extract(r.body, '$.workspace') FROM ("
                "SELECT seq, run_id, body FROM task_traces WHERE kind='export' "
                "ORDER BY seq DESC LIMIT ?) t "
                "JOIN records r ON r.kind='runs' AND r.id=t.run_id ORDER BY t.seq DESC",
                (_MAX_EXPORTS,),
            ).fetchall()
        return [
            json.loads(body)
            | dict(run_id=run_id, objective=objective or "", workspace=workspace or "")
            for run_id, body, objective, workspace in rows
        ]

    def strength_results(self) -> dict[str, list[dict]]:
        """How each model did per job, from the latest stored runs."""
        found: dict[tuple, dict] = {}
        with self.engine.connect() as c:
            bodies = c.exec_driver_sql(
                "SELECT body FROM summaries ORDER BY created DESC,id LIMIT ?",
                (_MAX_RESULT_RUNS,),
            ).scalars()
            for step in (s for b in bodies for s in json.loads(b).get("outcomes", [])):
                key = step["job"], step["provider"], step["model"]
                row = found.setdefault(
                    key,
                    dict(
                        provider=step["provider"],
                        model=step["model"],
                        steps=0,
                        checks_passed=0,
                        checks_failed=0,
                        approved=0,
                        changes_requested=0,
                        tokens=[],
                    ),
                )
                row["steps"] += 1
                row["checks_passed"] += step["checks"] is True
                row["checks_failed"] += step["checks"] is False
                row["approved"] += step["verdict"] == "approve"
                row["changes_requested"] += step["verdict"] == "changes"
                if step["tokens"] is not None:
                    row["tokens"].append(step["tokens"])
        jobs: dict[str, list[dict]] = {}
        for (job, _, _), row in sorted(found.items(), key=lambda x: (-x[1]["steps"], x[0])):
            tokens = row.pop("tokens")
            row["avg_tokens"] = round(sum(tokens) / len(tokens)) if tokens else None
            jobs.setdefault(job, []).append(row)
        return jobs

    def all(self, kind):
        with self.engine.connect() as c:
            return {
                k: json.loads(v)
                for k, v in c.exec_driver_sql(
                    "SELECT id,body FROM records WHERE kind=? ORDER BY rowid DESC",
                    (kind,),
                )
            }

    def registry(self):
        return {k: self.all(k) for k in schemas}

    def edit(self, kind, key, item):
        with self.engine.begin() as conn:
            raw = conn.exec_driver_sql(
                "SELECT body FROM records WHERE kind=? AND id=?", (kind, key)
            ).scalar()
            old = json.loads(raw) if raw else {}
            if item is None:
                conn.exec_driver_sql(
                    "DELETE FROM records WHERE kind=? AND id=?", (kind, key)
                )
            else:
                item.update(version=old.get("version", 0) + 1, updated=now())
                self.put(kind, item, conn)
            self.event(
                conn, "", key, "deleted" if item is None else "saved", dict(kind=kind)
            )
        return item

    def event(self, c, run, task, status, data):
        c.exec_driver_sql(
            "INSERT INTO events(run,body) VALUES(?,?)",
            (run, json.dumps(dict(task=task, status=status, data=data, created=now()))),
        )

    def save(self, run, task, status, data):
        with self.engine.begin() as c:
            self.put("runs", run, c)
            self.summarize(c, run)
            self.event(c, run["id"], task, status, data)

    def events(self, key):
        with self.engine.connect() as c:
            return [
                json.loads(row[0])
                for row in c.exec_driver_sql(
                    "SELECT body FROM events WHERE run=? ORDER BY seq", (key,)
                )
            ]

    def record_ledger(
        self,
        run_id: str,
        project_id: str,
        task_id: str,
        provider: str,
        model: str,
        role: str,
        input_tokens: int | None,
        output_tokens: int | None,
        total_tokens: int | None,
        source: str,
        cached_tokens: int | None = None,
    ) -> None:
        if not isinstance(source, str) or not source.strip():
            raise ValueError("source must be a non-empty string")
        _check_tokens("input_tokens", input_tokens)
        _check_tokens("output_tokens", output_tokens)
        _check_tokens("total_tokens", total_tokens)
        _check_tokens("cached_tokens", cached_tokens)
        with self.engine.begin() as c:
            c.exec_driver_sql(
                "INSERT INTO ledger("
                "run_id, project_id, task_id, provider, model, role, "
                "input_tokens, output_tokens, total_tokens, source, created, "
                "cached_tokens"
                ") VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    run_id,
                    project_id,
                    task_id,
                    provider,
                    model,
                    role,
                    input_tokens,
                    output_tokens,
                    total_tokens,
                    source,
                    now(),
                    cached_tokens,
                ),
            )

    def usage_summary(
        self,
        project_id: str | None = None,
        provider: str | None = None,
        days: int = 30,
    ) -> dict:
        days = max(1, min(int(days), 3650))
        cutoff = (datetime.now(UTC) - timedelta(days=days)).isoformat()
        clauses = ["created >= ?"]
        params: list = [cutoff]
        if project_id is not None:
            clauses.append("project_id = ?")
            params.append(project_id)
        if provider is not None:
            clauses.append("provider = ?")
            params.append(provider)
        where = " AND ".join(clauses)
        args = tuple(params)
        with self.engine.connect() as c:
            totals = c.exec_driver_sql(
                f"SELECT {_USAGE_COLS} FROM ledger WHERE {where}", args  # noqa: S608
            ).fetchone()
            provider_rows = c.exec_driver_sql(
                f"SELECT provider, {_USAGE_COLS} FROM ledger "  # noqa: S608
                f"WHERE {where} GROUP BY provider ORDER BY provider",
                args,
            ).fetchall()
            model_rows = c.exec_driver_sql(
                f"SELECT provider, model, {_USAGE_COLS} FROM ledger "  # noqa: S608
                f"WHERE {where} GROUP BY provider, model ORDER BY provider, model",
                args,
            ).fetchall()
            day_rows = c.exec_driver_sql(
                f"SELECT substr(created, 1, 10) AS day, {_USAGE_COLS} FROM ledger "  # noqa: S608
                f"WHERE {where} GROUP BY day ORDER BY day",
                args,
            ).fetchall()
        mi, mo, mt, mc, ei, eo, et, ec, cached, cache_base = totals
        return {
            "days": days,
            "since": cutoff,
            "measured": {
                "input_tokens": mi,
                "output_tokens": mo,
                "total_tokens": mt,
                "entries": mc,
                "cached_tokens": cached,
                "measured_cache_base_tokens": cache_base,
            },
            "estimated": {
                "input_tokens": ei,
                "output_tokens": eo,
                "total_tokens": et,
                "entries": ec,
            },
            "by_provider": [
                {"provider": row[0]} | _usage_row(row[1:]) for row in provider_rows
            ],
            "by_model": [
                {"provider": row[0], "model": row[1]} | _usage_row(row[2:])
                for row in model_rows
            ],
            "by_day": [{"day": row[0]} | _usage_row(row[1:]) for row in day_rows],
        }

    def append_trace(self, run_id: str, task_id: str, kind: str, body: dict) -> dict:
        created = now()
        encoded = json.dumps(body)
        with self.engine.begin() as c:
            cur = c.exec_driver_sql(
                "INSERT INTO task_traces(run_id, task_id, kind, body, created) "
                "VALUES(?,?,?,?,?)",
                (run_id, task_id, kind, encoded, created),
            )
            seq = cur.lastrowid
        return {
            "seq": seq,
            "run_id": run_id,
            "task_id": task_id,
            "kind": kind,
            "body": json.loads(encoded),
            "created": created,
        }

    def traces(
        self,
        run_id: str,
        task_id: str | None = None,
        after_seq: int = 0,
        limit: int = 200,
    ) -> list[dict]:
        limit = max(1, min(int(limit), 500))
        after_seq = max(0, int(after_seq))
        clauses = ["run_id = ?", "seq > ?"]
        params: list = [run_id, after_seq]
        if task_id is not None:
            clauses.append("task_id = ?")
            params.append(task_id)
        params.append(limit)
        where = " AND ".join(clauses)
        with self.engine.connect() as c:
            rows = c.exec_driver_sql(
                "SELECT seq, run_id, task_id, kind, body, created "  # noqa: S608
                f"FROM task_traces WHERE {where} ORDER BY seq ASC LIMIT ?",
                tuple(params),
            ).fetchall()
        return [
            {
                "seq": seq,
                "run_id": r_id,
                "task_id": t_id,
                "kind": kind,
                "body": json.loads(body),
                "created": created,
            }
            for seq, r_id, t_id, kind, body, created in rows
        ]

    def save_checkpoint(
        self,
        run_id: str,
        task_id: str,
        status: str,
        output: str = "",
        patch: str = "",
        verifier: dict | list | None = None,
    ) -> None:
        verifier_json = json.dumps(verifier) if verifier is not None else ""
        updated = now()
        with self.engine.begin() as c:
            c.exec_driver_sql(
                "INSERT OR REPLACE INTO checkpoints("
                "run_id, task_id, status, output, patch, verifier_json, updated"
                ") VALUES(?,?,?,?,?,?,?)",
                (run_id, task_id, status, output, patch, verifier_json, updated),
            )

    def checkpoints(self, run_id: str) -> dict[str, dict]:
        with self.engine.connect() as c:
            rows = c.exec_driver_sql(
                "SELECT task_id, status, output, patch, verifier_json, updated "
                "FROM checkpoints WHERE run_id=? ORDER BY task_id",
                (run_id,),
            ).fetchall()
        return {
            task_id: {
                "task_id": task_id,
                "status": status,
                "output": output,
                "patch": patch,
                "verifier": json.loads(verifier_json) if verifier_json else None,
                "updated": updated,
            }
            for task_id, status, output, patch, verifier_json, updated in rows
        }

    def delete_run(self, run_id: str) -> bool:
        """Delete a run and its operational artifacts, preserving ledger history."""
        if not run_id:
            return False
        with self.engine.begin() as c:
            deleted_run = c.exec_driver_sql(
                "DELETE FROM records WHERE kind='runs' AND id=?", (run_id,)
            ).rowcount
            deleted_summary = c.exec_driver_sql(
                "DELETE FROM summaries WHERE id=?", (run_id,)
            ).rowcount
            c.exec_driver_sql("DELETE FROM events WHERE run=?", (run_id,))
            c.exec_driver_sql("DELETE FROM task_traces WHERE run_id=?", (run_id,))
            c.exec_driver_sql("DELETE FROM checkpoints WHERE run_id=?", (run_id,))
        return bool(deleted_run or deleted_summary)
