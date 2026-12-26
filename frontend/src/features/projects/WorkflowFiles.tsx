import { useCallback, useEffect, useState } from "react";
import { Download, RefreshCw, Upload } from "lucide-react";
import { api } from "../../api/client";
import { confirmDialog } from "../../api/desktop";
import type { Entry, WorkflowFile } from "../../api/types";
import { ErrorState } from "../../ui/States";
import { formatCommands } from "../dag/DagEditor";

const commandsOf = (file: WorkflowFile) => [
  ...new Set(
    file.steps.flatMap((step) =>
      step.verify_commands.map((argv) => formatCommands([argv])),
    ),
  ),
];

function importQuestion(file: WorkflowFile) {
  const commands = commandsOf(file);
  const writers = file.steps.filter((s) => s.mode === "workspace-write");
  return [
    `Import "${file.name}" from ${file.path} as a team?`,
    commands.length
      ? "Importing allows these commands to run on this computer:\n" +
        commands.map((c) => "  " + c).join("\n")
      : "It does not add any check commands.",
    writers.length
      ? "Steps that can edit files: " + writers.map((s) => s.id).join(", ")
      : "No step can edit files.",
  ].join("\n\n");
}

const message = (e: unknown) => (e instanceof Error ? e.message : String(e));

/** Team workflows kept as files inside the project's repository. */
export default function WorkflowFiles({
  project,
  teams,
  reload,
}: {
  project: string;
  teams: Entry[];
  reload: () => void;
}) {
  const [files, setFiles] = useState<WorkflowFile[] | null>(null);
  const [unavailable, setUnavailable] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [team, setTeam] = useState("");
  const base = `projects/${encodeURIComponent(project)}/workflow-files`;

  const load = useCallback(async () => {
    try {
      const data = await api<unknown>(base);
      setFiles(Array.isArray(data) ? (data as WorkflowFile[]) : []);
    } catch (e) {
      if (message(e) === "Not Found") setUnavailable(true);
      else setError(message(e));
      setFiles([]);
    }
  }, [base]);
  useEffect(() => {
    void load();
  }, [load]);

  async function run(task: () => Promise<void>) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await task();
    } catch (e) {
      setError(message(e));
    } finally {
      await load();
      setBusy(false);
    }
  }

  async function importFile(file: WorkflowFile) {
    if (!(await confirmDialog(importQuestion(file), "Import workflow"))) return;
    await run(async () => {
      await api(base + "/import", "POST", {
        path: file.path,
        digest: file.digest,
        approved: true,
      });
      setNotice(`Imported "${file.name}". You can now pick it as a team.`);
      reload();
    });
  }

  async function exportTeam() {
    const name = teams.find((t) => t.id === team)?.name ?? team;
    const ok = await confirmDialog(
      `Write the team "${name}" to a file in this project's repository?`,
      "Save team",
    );
    if (!ok) return;
    await run(async () => {
      const send = (overwrite: boolean) =>
        api<{ path: string }>(base + "/export", "POST", {
          team,
          approved: true,
          overwrite,
        });
      let saved;
      try {
        saved = await send(false);
      } catch (e) {
        if (!/already exists/i.test(message(e))) throw e;
        const replace = await confirmDialog(
          message(e) + "\n\nReplace the file in the repository?",
          "Replace file",
        );
        if (!replace) return;
        saved = await send(true);
      }
      setNotice(`Saved to ${saved.path}.`);
    });
  }

  if (unavailable)
    return <p>Workflow files are not available in this version yet.</p>;
  return (
    <div className="workflow-files" data-testid="workflow-files">
      <p>
        Teams saved as files in the repository, so everyone working on it can
        use the same steps. Nothing is used until you import it.
      </p>
      <ErrorState message={error} />
      {notice && (
        <p className="project-notice" role="status">
          {notice}
        </p>
      )}
      {files === null && <p>Looking for files…</p>}
      {files?.length === 0 && !error && <p>No workflow files found.</p>}
      {files?.map((file) => (
        <section
          className="workflow-file"
          key={file.path}
          aria-label={file.path}
        >
          <div className="workflow-head">
            <div>
              <strong>{file.name || file.path}</strong>
              <small>{file.path}</small>
            </div>
            {file.imported && <span className="pill">Imported</span>}
          </div>
          {!file.valid && <p role="alert">{file.error}</p>}
          {file.steps.length > 0 && (
            <ol>
              {file.steps.map((step) => (
                <li key={step.id}>
                  <b>{step.id}</b> · {step.agent} ·{" "}
                  {step.mode === "workspace-write"
                    ? "Can edit files"
                    : "Read only"}
                  {step.fallback_model &&
                    ` · Backup model: ${step.fallback_model}`}
                  {step.duty && <small>{step.duty}</small>}
                  {step.verify_commands.map((argv, i) => (
                    <code key={i}>{formatCommands([argv])}</code>
                  ))}
                </li>
              ))}
            </ol>
          )}
          {file.valid && (
            <button
              type="button"
              disabled={busy}
              aria-label={`Import ${file.name}`}
              onClick={() => void importFile(file)}
            >
              <Download /> {file.imported ? "Import again" : "Import"}
            </button>
          )}
        </section>
      ))}
      <label>
        Save a team to this project
        <select value={team} onChange={(e) => setTeam(e.target.value)}>
          <option value="">Choose a team…</option>
          {teams.map((t) => (
            <option key={t.id} value={t.id}>
              {t.name}
            </option>
          ))}
        </select>
      </label>
      <div className="project-button-row workflow-actions">
        <button type="button" disabled={busy} onClick={() => void run(load)}>
          <RefreshCw /> Check for files
        </button>
        <button
          type="button"
          disabled={busy || !team}
          onClick={() => void exportTeam()}
        >
          <Upload /> Save team
        </button>
      </div>
    </div>
  );
}
