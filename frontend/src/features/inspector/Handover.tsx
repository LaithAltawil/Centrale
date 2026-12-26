import { useState } from "react";
import { BookmarkPlus } from "lucide-react";
import { api } from "../../api/client";
import type { Entry } from "../../api/types";
import { ErrorState } from "../../ui/States";

const SECTION =
  /^[\s#*>-]*(found|decided|changed|open questions|watch out)\**\s*(?::\**\s*(.*))?$/i;

/** Splits the handover into single notes, each under its section. */
function parse(handover: string) {
  const notes: { section: string; text: string }[] = [];
  let section = "Note";
  for (const line of handover.split(/\r?\n/)) {
    const head = SECTION.exec(line);
    if (head)
      section = head[1][0].toUpperCase() + head[1].slice(1).toLowerCase();
    const text = (head ? (head[2] ?? "") : line)
      .replace(/^\s*(?:[-*•]|\d+\.)\s+/, "")
      .trim();
    if (text) notes.push({ section, text });
  }
  return notes;
}

export default function Handover({
  handover,
  project,
  onSaved,
}: {
  handover: string;
  project?: Entry;
  onSaved: () => void;
}) {
  const [editing, setEditing] = useState<{ at: number; text: string }>();
  const [saved, setSaved] = useState<number[]>([]);
  const [busy, pending] = useState(false);
  const [error, fail] = useState("");
  const notes = parse(handover);

  async function save() {
    if (!editing || !project) return;
    const text = editing.text.trim();
    const id = "note-" + crypto.randomUUID();
    pending(true);
    fail("");
    try {
      await api(`knowledge/${id}`, "PUT", {
        id,
        name: text.split("\n")[0].slice(0, 80),
        instructions: text,
        project: project.id,
      });
      setSaved([...saved, editing.at]);
      setEditing(undefined);
      onSaved();
    } catch (e) {
      fail(String(e));
    } finally {
      pending(false);
    }
  }

  return (
    <div className="handover">
      <strong>Handover to the next step</strong>
      {!project && (
        <small>This run has no project, so notes cannot be saved.</small>
      )}
      <ul>
        {notes.map((note, i) => (
          <li key={i}>
            <span className="pill">{note.section}</span>
            <span>{note.text}</span>
            {project &&
              (saved.includes(i) ? (
                <small role="status">Saved to {project.name}</small>
              ) : (
                editing?.at !== i && (
                  <button
                    type="button"
                    onClick={() => {
                      fail("");
                      setEditing({ at: i, text: note.text });
                    }}
                  >
                    <BookmarkPlus /> Remember for this project
                  </button>
                )
              ))}
            {project && editing?.at === i && (
              <div className="remember">
                <textarea
                  autoFocus
                  rows={3}
                  maxLength={4000}
                  aria-label="Project note"
                  value={editing.text}
                  onChange={(e) => setEditing({ at: i, text: e.target.value })}
                />
                <small>
                  Saves to project “{project.name}”. Later runs of this project
                  send it to every model.
                </small>
                <ErrorState message={error} />
                <button
                  type="button"
                  className="primary"
                  disabled={busy || !editing.text.trim()}
                  onClick={() => void save()}
                >
                  Save note
                </button>
                <button type="button" onClick={() => setEditing(undefined)}>
                  Cancel
                </button>
              </div>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}
