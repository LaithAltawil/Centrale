import { useState } from "react";
import { Pencil, Trash2 } from "lucide-react";
import { api } from "../../api/client";
import { confirmDialog } from "../../api/desktop";
import type { Entry } from "../../api/types";
import { ErrorState } from "../../ui/States";

/** Notes remembered from earlier runs. Every model in this project gets them. */
export default function Notes({
  notes,
  reload,
}: {
  notes: Entry[];
  reload: () => void;
}) {
  const [editing, setEditing] = useState<{ id: string; text: string }>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function change(note: Entry, method: "PUT" | "DELETE") {
    setBusy(true);
    setError("");
    try {
      const text = editing?.text.trim() ?? "";
      await api(
        `knowledge/${encodeURIComponent(note.id)}`,
        method,
        method === "PUT"
          ? {
              ...note,
              name: text.split("\n")[0].slice(0, 80),
              instructions: text,
            }
          : undefined,
      );
      setEditing(undefined);
      reload();
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }

  if (!notes.length)
    return (
      <p>
        None yet. In a run, choose “Remember for this project” on a handover
        note.
      </p>
    );
  return (
    <>
      <ErrorState message={error} />
      <ul className="notes">
        {notes.map((note) =>
          editing?.id === note.id ? (
            <li key={note.id}>
              <textarea
                autoFocus
                rows={3}
                maxLength={4000}
                aria-label="Project note"
                value={editing.text}
                onChange={(e) =>
                  setEditing({ id: note.id, text: e.target.value })
                }
              />
              <button
                type="button"
                disabled={busy || !editing.text.trim()}
                onClick={() => void change(note, "PUT")}
              >
                Save note
              </button>
              <button type="button" onClick={() => setEditing(undefined)}>
                Cancel
              </button>
            </li>
          ) : (
            <li key={note.id}>
              <span>{String(note.instructions)}</span>
              <button
                type="button"
                aria-label={`Edit note ${note.name}`}
                onClick={() =>
                  setEditing({
                    id: note.id,
                    text: String(note.instructions),
                  })
                }
              >
                <Pencil />
              </button>
              <button
                type="button"
                aria-label={`Remove note ${note.name}`}
                disabled={busy}
                onClick={() =>
                  void (async () => {
                    if (
                      await confirmDialog(
                        "Remove this note? Later runs will not get it.",
                        "Remove note",
                      )
                    )
                      await change(note, "DELETE");
                  })()
                }
              >
                <Trash2 />
              </button>
            </li>
          ),
        )}
      </ul>
    </>
  );
}
