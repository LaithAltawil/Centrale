import { useEffect, useState } from "react";
import { ExternalLink, RefreshCw } from "lucide-react";
import { api } from "../../api/client";

type Update = { current: string; latest: string; url: string };
const KEY = "centrale-check-updates";

function wanted() {
  try {
    return window.localStorage.getItem(KEY) === "yes";
  } catch {
    return false;
  }
}

function NewVersion({ update }: { update: Update }) {
  return (
    <span>
      Centrale {update.latest} is available. You have {update.current}.{" "}
      <a
        href={update.url}
        target="_blank"
        rel="noreferrer"
        className="inline-flex items-center gap-1 underline"
      >
        See what changed
        <ExternalLink />
      </a>
    </span>
  );
}

/** Looks once when the app opens, only for users who turned that on. */
export function UpdateNotice() {
  const [update, setUpdate] = useState<Update>();
  useEffect(() => {
    if (!wanted()) return;
    let open = true;
    api<Update>("updates").then(
      (found) => open && setUpdate(found),
      () => undefined, // Being offline is not worth a message at every start.
    );
    return () => {
      open = false;
    };
  }, []);
  if (!update?.url) return null;
  return (
    <p role="status">
      <NewVersion update={update} />
    </p>
  );
}

export function UpdateSettings() {
  const [auto, setAuto] = useState(wanted);
  const [busy, setBusy] = useState(false);
  const [update, setUpdate] = useState<Update>();
  const [error, setError] = useState("");

  async function check() {
    setBusy(true);
    setError("");
    setUpdate(undefined);
    try {
      setUpdate(await api<Update>("updates"));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  function choose(on: boolean) {
    setAuto(on);
    try {
      window.localStorage.setItem(KEY, on ? "yes" : "no");
    } catch {
      // ignore storage errors
    }
  }

  return (
    <article className="provider-card" aria-labelledby="updates-title">
      <h2 id="updates-title">New versions</h2>
      <p>
        Asks GitHub for the list of Centrale releases. Nothing is downloaded or
        installed.
      </p>
      <div className="flex flex-wrap gap-3 items-center">
        <button disabled={busy} onClick={() => void check()}>
          <RefreshCw />
          {busy ? "Checking…" : "Check for a new version"}
        </button>
        <label className="inline-flex items-center gap-2">
          <input
            type="checkbox"
            checked={auto}
            onChange={(e) => choose(e.target.checked)}
          />
          Also check when Centrale opens
        </label>
      </div>
      <p role="status">
        {error ||
          (update &&
            (update.url ? (
              <NewVersion update={update} />
            ) : (
              `No newer version found. You have ${update.current}.`
            )))}
      </p>
    </article>
  );
}
