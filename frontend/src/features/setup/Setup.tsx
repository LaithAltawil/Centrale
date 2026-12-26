import { useEffect, useRef, useState } from "react";
import {
  ArrowLeft,
  ArrowRight,
  Check,
  Download,
  ExternalLink,
  FlaskConical,
  FolderOpen,
  KeyRound,
  RefreshCw,
  TriangleAlert,
} from "lucide-react";
import { api } from "../../api/client";
import { isTauri, pickFolder } from "../../api/desktop";
import type { AppState, Entry, Provider } from "../../api/types";
import Logo from "../../ui/Logo";
import { ErrorState } from "../../ui/States";
import StatusBadge from "../../ui/StatusBadge";
import { formatCommands, hasOpenQuote, parseCommands } from "../dag/commands";
import { makeId } from "../projects/id";
import { confirmAction, guides, needsKey } from "../providers/actions";
import { providerName } from "../providers/names";
import SetupHelp from "../providers/SetupHelp";
import {
  blocked,
  choicesOf,
  modelName,
  resolveAuto,
} from "../strengths/resolve";
import type { Start } from "./start";
import "./setup.css";

const STEPS = ["Welcome", "AI tools", "Project", "Strengths", "First run"];

const ABOUT: Record<string, string> = {
  agy: "Google’s coding tool. Sign in with a Google account.",
  claude: "Anthropic’s coding tool. Needs an Anthropic API key.",
  codex: "OpenAI’s coding tool. Needs an OpenAI API key.",
  opencode: "Open source. Works with API keys from several companies.",
};

type Found = {
  name: string;
  setup_command: string[];
  checks: string[][];
  missing: string[];
  guide: string;
};

export default function Setup({
  state,
  busy,
  error,
  post,
  reload,
  onDone,
}: {
  state: AppState;
  busy: boolean;
  error: string;
  post: (url: string, body?: unknown) => Promise<void>;
  reload: () => void;
  /** Without a start the user only wants to look around. */
  onDone: (start?: Start) => void;
}) {
  const [step, setStep] = useState(0);
  const [project, setProject] = useState<Entry>();
  const heading = useRef<HTMLHeadingElement>(null);
  const moved = useRef(false);
  useEffect(() => {
    // A screen reader hears the new step. The first one is read anyway.
    if (moved.current) heading.current?.focus();
    window.scrollTo(0, 0);
  }, [step]);
  function go(to: number) {
    moved.current = true;
    setStep(to);
  }

  const tools = state.providers.filter((p) => p.id !== "deepcode");
  const connected = tools.filter((p) => p.available);
  const chosen = project ?? state.projects[0];
  const titles = [
    "Every model has a strength",
    "Connect your AI tools",
    "Choose a project",
    "Who is best at what?",
    "Your first run",
  ];

  return (
    <div className="onboarding" data-testid="setup">
      <header>
        <div className="setup-brand">
          <Logo />
          centrale
        </div>
        <ol className="setup-line" aria-label="Setup steps">
          {STEPS.map((name, i) => (
            <li
              key={name}
              className={i < step ? "past" : i === step ? "now" : ""}
              aria-current={i === step ? "step" : undefined}
            >
              <span>{i < step && <Check aria-label="Done:" />}</span>
              {name}
            </li>
          ))}
        </ol>
        <button type="button" onClick={() => onDone()}>
          Skip setup
        </button>
      </header>

      <main>
        <h1 ref={heading} tabIndex={-1}>
          {titles[step]}
        </h1>
        <ErrorState message={error} />
        {step === 0 && <Welcome />}
        {step === 1 && (
          <Tools
            tools={tools}
            busy={busy}
            post={post}
            any={!!connected.length}
          />
        )}
        {step === 2 && (
          <ProjectStep
            state={state}
            chosen={chosen}
            onChosen={(entry) => {
              setProject(entry);
              reload();
            }}
          />
        )}
        {step === 3 && <Best state={state} reload={reload} />}
        {step === 4 && (
          <FirstRun
            chosen={chosen}
            tools={connected.length}
            onDone={onDone}
            fixTools={() => go(1)}
          />
        )}
      </main>

      <footer>
        {step > 0 && (
          <button type="button" onClick={() => go(step - 1)}>
            <ArrowLeft /> Back
          </button>
        )}
        {step < STEPS.length - 1 && (
          <button
            type="button"
            className="primary"
            onClick={() => go(step + 1)}
          >
            {step === 0
              ? "Get started"
              : (step === 1 && !connected.length) || (step === 2 && !chosen)
                ? "Continue without one"
                : "Continue"}
            <ArrowRight />
          </button>
        )}
      </footer>
    </div>
  );
}

function Welcome() {
  return (
    <>
      <p className="setup-lead">
        Centrale puts each AI model to work where it is best, gives them all the
        same context and checks the result with your own tests.
      </p>
      <ul className="promises">
        <li>
          <b>You choose who does what</b>
          <span>Pick the best model for research, code and review.</span>
        </li>
        <li>
          <b>Your files stay as they are</b>
          <span>
            Agents edit a separate copy. You review the change and export it to
            a new branch.
          </span>
        </li>
        <li>
          <b>You see the plan first</b>
          <span>Which models, what they may do and the token limit.</span>
        </li>
      </ul>
      <small className="setup-note">
        Setup takes a few minutes. The tools you connect send your goal and the
        code they read to their makers. Centrale is independent and not
        affiliated with any of them. You are responsible for your accounts,
        charges and following each provider’s terms. Review all output.
      </small>
    </>
  );
}

function Tools({
  tools,
  busy,
  any,
  post,
}: {
  tools: Provider[];
  busy: boolean;
  any: boolean;
  post: (url: string, body?: unknown) => Promise<void>;
}) {
  const [active, setActive] = useState("");
  async function act(id: string, kind: string) {
    if (!(await confirmAction(id, kind))) return;
    setActive(id);
    try {
      await post(`providers/${id}/${kind}`, { approved: true });
    } finally {
      setActive("");
    }
  }
  return (
    <>
      <p className="setup-lead">
        One is enough to start. With two or more, each can do what it is best
        at, and one can review another.
      </p>
      <ul className="tools">
        {!tools.length && <li role="status">Checking your tools…</li>}
        {tools.map((p) => (
          <li key={p.id} data-testid={"tool-" + p.id}>
            <div className="tool-head">
              <div>
                <b>{providerName(p.id)}</b>
                <small>{p.available ? p.details : ABOUT[p.id]}</small>
              </div>
              <StatusBadge status={p.available ? "available" : "setup"}>
                {p.available
                  ? "Ready"
                  : p.policy_blocked || needsKey(p)
                    ? "API key needed"
                    : p.installed
                      ? "Not connected"
                      : "Not installed"}
              </StatusBadge>
              {!p.available && p.id !== "claude" && !p.installed && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void act(p.id, "install")}
                >
                  <Download />
                  {active === p.id ? "Setting up…" : "Install"}
                </button>
              )}
              {!p.available && p.can_login && p.managed && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void act(p.id, "login")}
                >
                  <KeyRound /> Sign in
                </button>
              )}
              {!p.available && (
                <a href={guides[p.id]} target="_blank" rel="noreferrer">
                  Guide <ExternalLink />
                </a>
              )}
            </div>
            {!p.available && p.installed && <small>{p.details}</small>}
            <SetupHelp provider={p} />
          </li>
        ))}
      </ul>
      <button
        type="button"
        disabled={busy}
        onClick={() => void post("refresh")}
      >
        <RefreshCw /> {busy ? "Checking…" : "Check again"}
      </button>
      {!any && tools.length > 0 && (
        <p>You can look around without a tool, but runs need one.</p>
      )}
    </>
  );
}

function ProjectStep({
  state,
  chosen,
  onChosen,
}: {
  state: AppState;
  chosen?: Entry;
  onChosen: (project: Entry) => void;
}) {
  const [folder, setFolder] = useState("");
  const [found, setFound] = useState<Found>();
  const [name, setName] = useState("");
  const [checks, setChecks] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [adding, setAdding] = useState(!chosen);

  async function attempt(work: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await work();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  const look = (path: string) =>
    attempt(async () => {
      setFound(undefined);
      const result = await api<Found>("setup/inspect", "POST", {
        workspace: path,
      });
      setFound(result);
      setName(result.name);
      setChecks(formatCommands(result.checks));
    });
  async function browse() {
    const picked = await pickFolder("Choose a Git repository");
    if (!picked) return;
    setFolder(picked);
    await look(picked);
  }
  const save = () =>
    attempt(async () => {
      if (checks.split("\n").some(hasOpenQuote))
        throw Error("A command has a quote that is not closed.");
      const id = makeId(name, state.projects);
      const saved = await api<Entry>(`projects/${id}`, "PUT", {
        id,
        name: name.trim(),
        workspace: folder.trim(),
        setup_command: found?.setup_command ?? [],
        checks: parseCommands(checks),
      });
      onChosen(saved);
      setAdding(false);
      setFound(undefined);
      setFolder("");
    });
  const sample = () =>
    attempt(async () => {
      onChosen(await api<Entry>("setup/sample", "POST"));
      setAdding(false);
    });

  if (chosen && !adding)
    return (
      <>
        <div className="chosen" role="status">
          <Check />
          <div>
            <b>{chosen.name}</b>
            <small>{String(chosen.workspace || "No folder")}</small>
          </div>
        </div>
        <button type="button" onClick={() => setAdding(true)}>
          Add another project
        </button>
      </>
    );

  return (
    <>
      <p className="setup-lead">
        Use a Git repository you trust, or try a small sample first.
      </p>
      <ErrorState message={error} />
      <div className="project-choices">
        <article>
          <h2>Your own project</h2>
          <div className="folder-row">
            <input
              aria-label="Repository folder"
              placeholder="Full path of the folder"
              value={folder}
              onChange={(e) => {
                setFolder(e.target.value);
                setFound(undefined);
              }}
            />
            {isTauri() && (
              <button
                type="button"
                disabled={busy}
                onClick={() => void browse()}
              >
                <FolderOpen /> Browse
              </button>
            )}
          </div>
          {!found && (
            <button
              type="button"
              className="primary"
              disabled={busy || !folder.trim()}
              onClick={() => void look(folder.trim())}
            >
              {busy ? "Looking…" : "Use this folder"}
            </button>
          )}
          {found && (
            <div className="found">
              <label>
                Name
                <input value={name} onChange={(e) => setName(e.target.value)} />
              </label>
              <label>
                Tests to run after a change, one command per line
                <textarea
                  rows={2}
                  value={checks}
                  placeholder="For example: npm test"
                  onChange={(e) => setChecks(e.target.value)}
                />
              </label>
              <small>
                {found.checks.length
                  ? "Suggested from your project’s files. Change it if it is wrong."
                  : "No tests were found. You can add them later in Projects."}
                {found.setup_command.length > 0 &&
                  ` Before each run: ${found.setup_command.join(" ")}.`}
                {found.guide &&
                  ` Every model will also get the rules in ${found.guide}.`}
              </small>
              {found.missing.length > 0 && (
                <p className="setup-warning">
                  <TriangleAlert /> {found.missing.join(", ")} was not found on
                  this computer. Install it, or the tests cannot run.
                </p>
              )}
              <button
                type="button"
                className="primary"
                disabled={busy || !name.trim()}
                onClick={() => void save()}
              >
                Add project
              </button>
            </div>
          )}
        </article>
        <article>
          <h2>A sample to play with</h2>
          <p>
            A tiny ticket shop with one bug on purpose. Centrale creates it in
            its own data folder, so nothing of yours is touched.
          </p>
          <button type="button" disabled={busy} onClick={() => void sample()}>
            <FlaskConical /> Use the sample
          </button>
        </article>
      </div>
    </>
  );
}

const MAIN_JOBS: [string, string, string, boolean][] = [
  ["research", "Research", "Reads the code and finds the facts", false],
  ["code", "Code", "Makes the change", true],
  ["review", "Review", "Looks for mistakes", false],
];

function Best({ state, reload }: { state: AppState; reload: () => void }) {
  const [saving, setSaving] = useState("");
  const [error, setError] = useState("");
  const models = state.models.filter((m) => m.id !== "auto" && m.enabled);
  async function choose(record: Entry, id: string) {
    setSaving(record.id);
    setError("");
    try {
      await api(`strengths/${record.id}`, "PUT", {
        ...record,
        choices: [id, ...choicesOf(record).filter((c) => c !== id)],
      });
      reload();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSaving("");
    }
  }
  return (
    <>
      <p className="setup-lead">
        Pick your first choice for the three main jobs. These are only starting
        picks, so go with your own opinion.
      </p>
      <ErrorState message={error} />
      <ul className="best">
        {MAIN_JOBS.map(([job, name, what, write]) => {
          const record = state.strengths?.find((s) => s.id === job);
          if (!record) return null;
          const first = choicesOf(record)[0] ?? "";
          const now = resolveAuto(state, job, write);
          return (
            <li key={job}>
              <label>
                <b>{name}</b>
                <small>{what}</small>
                <select
                  aria-label={"Best at " + name.toLowerCase()}
                  value={first}
                  disabled={!!saving}
                  onChange={(e) => void choose(record, e.target.value)}
                >
                  {!first && <option value="">Choose a model</option>}
                  {models.map((m) => (
                    <option key={m.id} value={m.id}>
                      {modelName(state, m.id)}
                      {blocked(state, m.id, write) && " (not ready)"}
                    </option>
                  ))}
                </select>
              </label>
              <small>
                {!now.model
                  ? "No connected model can do this yet."
                  : now.model.id === first
                    ? "Ready to use."
                    : `Until it is ready, ${modelName(state, now.model.id)} does this.`}
              </small>
            </li>
          );
        })}
      </ul>
      <p>
        The Strengths page has six more kinds of work, and shows how each model
        did on your own projects.
      </p>
    </>
  );
}

function FirstRun({
  chosen,
  tools,
  onDone,
  fixTools,
}: {
  chosen?: Entry;
  tools: number;
  onDone: (start?: Start) => void;
  fixTools: () => void;
}) {
  const sample = chosen?.id === "sample-project";
  if (!tools || !chosen)
    return (
      <>
        <p className="setup-lead">
          {!tools
            ? "Connect an AI tool to start a run. Until then you can look around."
            : "Add a project to work on code. Until then you can look around."}
        </p>
        <div className="setup-actions">
          {!tools && (
            <button type="button" className="primary" onClick={fixTools}>
              Connect a tool
            </button>
          )}
          <button type="button" onClick={() => onDone()}>
            Look around
          </button>
        </div>
      </>
    );
  return (
    <>
      <p className="setup-lead">
        Choose one for <b>{chosen.name}</b>. You will see the plan first, and
        nothing starts until you say so.
      </p>
      <div className="ideas">
        <button
          type="button"
          className="idea"
          onClick={() =>
            onDone({
              size: "quick",
              project: chosen.id,
              objective:
                "Explain how this project works: what it does, its main parts and how they fit together.",
            })
          }
        >
          <b>Ask a question</b>
          <small>
            One model reads the code and explains it. No files change. Fewest
            tokens.
          </small>
        </button>
        <button
          type="button"
          className="idea"
          onClick={() =>
            onDone({
              size: tools > 1 ? "full" : "quick",
              write: true,
              project: chosen.id,
              objective: sample
                ? String(chosen.objective)
                : "Fix this and add a test that proves it.\n\nWhat happens: \nWhat should happen: ",
            })
          }
        >
          <b>{sample ? "Fix the sample’s bug" : "Fix something small"}</b>
          <small>
            {tools > 1
              ? "One model researches, one writes and one reviews. Your tests run too."
              : "One model makes the change in a separate copy, then your tests run."}
          </small>
        </button>
      </div>
      <button type="button" onClick={() => onDone()}>
        Just look around
      </button>
    </>
  );
}
