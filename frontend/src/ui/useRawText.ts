import { useState } from "react";

/**
 * Keeps the text exactly as typed while the model receives the parsed value.
 * The text is re-formatted only when the model changes from somewhere else.
 */
export function useRawText<T>(
  value: T,
  format: (value: T) => string,
  parse: (raw: string) => T,
  onChange: (value: T) => void,
): [string, (raw: string) => void] {
  const [raw, setRaw] = useState(() => format(value));
  const inSync = JSON.stringify(parse(raw)) === JSON.stringify(value);
  const shown = inSync ? raw : format(value);
  if (!inSync) setRaw(shown);
  return [
    shown,
    (next) => {
      setRaw(next);
      onChange(parse(next));
    },
  ];
}
