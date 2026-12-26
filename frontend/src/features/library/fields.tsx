import { useState } from "react";
import { Check } from "lucide-react";
import type { Entry, Kind, Provider, Registry } from "../../api/types";
import { useRawText } from "../../ui/useRawText";
import { defaults, departments, labels, relation } from "./defaults";

const parseKeywords = (raw: string) =>
  raw
    .split(",")
    .map((v) => v.trim())
    .filter(Boolean);
const formatKeywords = (values: string[]) => values.join(", ");

function KeywordsField({
  value,
  onChange,
}: {
  value: string[];
  onChange: (value: string[]) => void;
}) {
  const [raw, edit] = useRawText(
    value,
    formatKeywords,
    parseKeywords,
    onChange,
  );
  return (
    <label>
      Keywords (comma separated)
      <input value={raw} onChange={(e) => edit(e.target.value)} />
    </label>
  );
}

/** Pick any number of entries. Long lists get a search box and scroll. */
function ChoiceList({
  label,
  options,
  value,
  empty,
  onChange,
}: {
  label: string;
  options: (Entry | Provider)[];
  value: string[];
  empty: string;
  onChange: (value: string[]) => void;
}) {
  const [query, search] = useState("");
  const nameOf = (x: Entry | Provider) => ("name" in x ? x.name : x.id);
  const shown = options.filter((x) =>
    `${nameOf(x)} ${x.id}`.toLowerCase().includes(query.trim().toLowerCase()),
  );
  return (
    <fieldset className="choice-list">
      <legend>
        {label} <small>{value.length} selected</small>
      </legend>
      {options.length > 8 && (
        <input
          type="search"
          aria-label={`Search ${label.toLowerCase()}`}
          placeholder="Search…"
          value={query}
          onChange={(e) => search(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && e.preventDefault()}
        />
      )}
      <div className="choice-options">
        {shown.map((x) => (
          <button
            type="button"
            key={x.id}
            aria-pressed={value.includes(x.id)}
            className={value.includes(x.id) ? "selected" : ""}
            onClick={() =>
              onChange(
                value.includes(x.id)
                  ? value.filter((v) => v !== x.id)
                  : [...value, x.id],
              )
            }
          >
            {value.includes(x.id) && <Check aria-hidden="true" />}
            {nameOf(x)}
          </button>
        ))}
        {!shown.length && <small>{options.length ? "No match." : empty}</small>}
      </div>
    </fieldset>
  );
}

export function CatalogField({
  name: key,
  kind,
  draft,
  state,
  editing,
  set,
}: {
  name: string;
  kind: Kind;
  draft: Entry;
  state: Registry;
  editing: boolean;
  set: (draft: Entry) => void;
}) {
  const value = draft[key],
    label = labels[key] ?? key[0].toUpperCase() + key.slice(1);
  const change = (v: Entry[string]) => set({ ...draft, [key]: v });
  const source =
    key === "model" && kind === "agents" ? "models" : relation[key];
  const sourceItems = source ? (state[source] ?? []) : [];
  const options = source
    ? sourceItems.filter((x) => kind !== source || x.id !== draft.id)
    : [];
  const choices = options.map((x) => (
    <option key={x.id} value={x.id}>
      {"name" in x ? x.name : x.id}
    </option>
  ));
  if (kind === "roles" && key === "department")
    return (
      <label key={key}>
        {label}
        <input
          value={String(value)}
          list="departments"
          required
          onChange={(e) => change(e.target.value)}
        />
        <datalist id="departments">
          {departments.map((d) => (
            <option key={d} value={d} />
          ))}
        </datalist>
      </label>
    );
  if (key === "mode")
    return (
      <label key={key}>
        When to use it
        <select value={String(value)} onChange={(e) => change(e.target.value)}>
          {["required", "automatic", "on-demand", "disabled"].map((mode) => (
            <option key={mode}>{mode}</option>
          ))}
        </select>
      </label>
    );
  if (key === "keywords" && Array.isArray(value))
    return <KeywordsField key={key} value={value} onChange={change} />;
  if (Array.isArray(value))
    return (
      <ChoiceList
        label={label}
        options={options}
        value={value}
        empty={`No other ${source} available`}
        onChange={change}
      />
    );
  if (typeof value === "boolean")
    return (
      <label key={key} className="check-row">
        <input
          type="checkbox"
          checked={value}
          onChange={(e) => change(e.target.checked)}
        />
        {label}
      </label>
    );
  return (
    <label key={key}>
      {key === "id" ? "ID" : label}
      {source ? (
        <select
          value={String(value ?? "")}
          required={key !== "reviewer" && kind !== "skills"}
          onChange={(e) => change(e.target.value)}
        >
          <option value="">
            {key === "project"
              ? "All projects"
              : kind === "skills"
                ? "All providers"
                : key === "reviewer"
                  ? "None"
                  : "Choose…"}
          </option>
          {choices}
        </select>
      ) : [
          "instructions",
          "criteria",
          "description",
          "responsibilities",
          "limitations",
          "outputs",
        ].includes(key) ? (
        <textarea
          rows={key === "instructions" ? 5 : 3}
          value={value}
          onChange={(e) => change(e.target.value)}
        />
      ) : (
        <input
          value={value ?? ""}
          autoFocus={key === "name"}
          disabled={editing && key === "id"}
          required={
            ["id", "name"].includes(key) ||
            typeof (defaults[kind] as Record<string, unknown>)[key] === "number"
          }
          type={
            typeof (defaults[kind] as Record<string, unknown>)[key] === "number"
              ? "number"
              : "text"
          }
          min={0}
          pattern={key === "id" ? "[a-zA-Z0-9_\\-]+" : undefined}
          placeholder={
            key === "model" ? "CLI default" : key === "id" ? "short-id" : ""
          }
          list={key === "model" ? "models" : undefined}
          onChange={(e) =>
            change(
              e.target.type === "number" && e.target.value !== ""
                ? Number(e.target.value)
                : e.target.value,
            )
          }
        />
      )}
    </label>
  );
}
