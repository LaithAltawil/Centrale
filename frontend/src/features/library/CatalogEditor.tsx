import { useState } from "react";
import { Trash2, X } from "lucide-react";
import { api } from "../../api/client";
import { confirmDialog } from "../../api/desktop";
import type { Entry, Kind, Registry } from "../../api/types";
import Dialog from "../../ui/Dialog";
import { ErrorState } from "../../ui/States";
import { defaults } from "./defaults";
import { CatalogField } from "./fields";

export default function CatalogEditor({
  kind,
  state,
  initial,
  editing,
  busy,
  error,
  fail,
  save,
  onClose,
}: {
  kind: Kind;
  state: Registry;
  initial: Entry;
  editing: boolean;
  busy: boolean;
  error: string;
  fail: (message: string) => void;
  save: (fn: () => Promise<unknown>) => Promise<void>;
  onClose: () => void;
}) {
  const [draft, set] = useState<Entry>(initial);
  const singular = kind.replace(/s$/, "");
  const path = () => kind + "/" + encodeURIComponent(draft.id);
  return (
    <Dialog
      label={`${editing ? "Edit" : "New"} ${singular}`}
      className="drawer catalog-drawer"
      busy={busy}
      dirty={JSON.stringify(draft) !== JSON.stringify(initial)}
      onClose={onClose}
      onSubmit={() => {
        if (!editing && state[kind].some((x) => x.id === draft.id)) {
          fail(
            "This ID already exists. Choose a different ID or edit the existing entry.",
          );
          return;
        }
        void save(() => api(path(), "PUT", draft));
      }}
    >
      {(close) => (
        <>
          <div className="drawer-head">
            <h2>
              {editing ? "Edit" : "New"} {singular}
            </h2>
            <button
              type="button"
              aria-label="Close editor"
              disabled={busy}
              onClick={close}
            >
              <X />
            </button>
          </div>
          <datalist id="models">
            {state.providers
              .find((p) => p.id === draft.provider)
              ?.models.map((m) => (
                <option key={m}>{m}</option>
              ))}
          </datalist>
          {["name", "id", ...Object.keys(defaults[kind])].map((name) => (
            <CatalogField
              key={name}
              name={name}
              kind={kind}
              draft={draft}
              state={state}
              editing={editing}
              set={set}
            />
          ))}
          {kind === "teams" &&
            Array.isArray(draft.members) &&
            [...new Set([...draft.members, String(draft.reviewer || "")])]
              .filter(Boolean)
              .map((id) => {
                const overrides = (draft.assignments ??
                  {}) as unknown as Record<string, string>;
                const duties = (draft.duties ?? {}) as unknown as Record<
                  string,
                  string
                >;
                const profile = state.agents.find((a) => a.id === id);
                return (
                  <fieldset className="team-member" key={id}>
                    <legend>
                      {profile?.name || id}
                      {id === draft.reviewer ? " (reviewer)" : ""}
                    </legend>
                    <label>
                      Assigned model
                      <select
                        value={overrides[id] || ""}
                        onChange={(e) => {
                          const values = { ...overrides };
                          if (e.target.value) values[id] = e.target.value;
                          else delete values[id];
                          set({
                            ...draft,
                            assignments: values,
                          } as unknown as Entry);
                        }}
                      >
                        <option value="">Use profile model</option>
                        {state.models
                          .filter((m) => m.enabled)
                          .map((m) => (
                            <option value={m.id} key={m.id}>
                              {m.name}
                            </option>
                          ))}
                      </select>
                    </label>
                    <label>
                      Team responsibility
                      <textarea
                        rows={2}
                        value={duties[id] || ""}
                        onChange={(e) =>
                          set({
                            ...draft,
                            duties: { ...duties, [id]: e.target.value },
                          } as unknown as Entry)
                        }
                      />
                    </label>
                  </fieldset>
                );
              })}
          <ErrorState message={error} />
          <div className="drawer-foot">
            {editing && (
              <button
                disabled={busy}
                type="button"
                className="delete"
                data-testid="catalog-delete-btn"
                onClick={() => {
                  void (async () => {
                    if (
                      await confirmDialog(
                        "Delete " + draft.name + "?",
                        "Confirm deletion",
                      )
                    ) {
                      void save(() => api(path(), "DELETE"));
                    }
                  })();
                }}
              >
                <Trash2 />
                Delete
              </button>
            )}
            <button disabled={busy} className="primary">
              Save {singular}
            </button>
          </div>
        </>
      )}
    </Dialog>
  );
}
