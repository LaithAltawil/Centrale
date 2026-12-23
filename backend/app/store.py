import json
from datetime import UTC, datetime

from sqlalchemy import create_engine

from .registry import clean, schemas, seeds, upgrade_role


def now():
    return datetime.now(UTC).isoformat()


class Store:
    def __init__(self, path):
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
                deleted = {
                    (kind, key)
                    for kind, key in sql(
                        """SELECT json_extract(body,'$.data.kind'),json_extract(body,'$.task') FROM events WHERE run='' AND json_extract(body,'$.status')='deleted'"""
                    )
                }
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
            interrupted = list(
                sql(
                    "SELECT id FROM summaries WHERE status IN ('running','queued')"
                ).scalars()
            )
        for key in interrupted:
            run = self.get("runs", key)
            if run["status"] in ("running", "queued"):
                run.update(
                    status="failed",
                    result="Interrupted on shutdown. Review before submitting again.",
                )
                for task in run["tasks"]:
                    if task["status"] in ["queued", "running", "retrying"]:
                        task.update(status="cancelled")
                self.save(run, "", "interrupted", {})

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
        summary["tasks"] = [
            {
                k: t.get(k)
                for k in ("id", "profile", "provider", "tokens", "source", "status")
            }
            for t in run["tasks"]
        ]
        c.exec_driver_sql(
            "INSERT OR REPLACE INTO summaries VALUES(?,?,?,?)",
            (run["id"], summary["created"], run["status"], json.dumps(summary)),
        )

    def recent(self, offset=0, limit=50):
        with self.engine.connect() as c:
            return [
                json.loads(row)
                for row in c.exec_driver_sql(
                    "SELECT body FROM summaries ORDER BY created DESC,id LIMIT ? OFFSET ?",
                    (limit, offset),
                ).scalars()
            ]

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
        old = self.get(kind, key) or {}
        with self.engine.begin() as c:
            if item is None:
                c.exec_driver_sql(
                    "DELETE FROM records WHERE kind=? AND id=?", (kind, key)
                )
            else:
                item.update(version=old.get("version", 0) + 1, updated=now())
                self.put(kind, item, c)
            self.event(
                c, "", key, "deleted" if item is None else "saved", dict(kind=kind)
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
