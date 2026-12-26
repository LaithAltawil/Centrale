import {
  ArrowRight,
  Bug,
  CircleDot,
  ExternalLink,
  MessageCircleQuestion,
  Users,
} from "lucide-react";
import type { AppState } from "../../api/types";
import type { Page } from "../../app/pages";
import Checklist from "./Checklist";
import type { Start } from "./start";
import "./setup.css";

const STATIONS = [
  ["You say what you want", "One goal, in your own words."],
  ["Each model does its job", "The best one for research, code or review."],
  ["Your tests run", "Centrale runs them itself, in a separate copy."],
  ["Another model reviews", "It can send the work back to be fixed."],
  ["You decide", "Export to a new branch or open a draft pull request."],
];

const WORDS = [
  ["Provider", "A coding tool that runs a model, such as Claude Code."],
  ["Strengths", "Your order of models for each kind of work."],
  ["Brief", "The goal and rules that every model in a run receives."],
  ["Handover", "Short notes that one model leaves for the next."],
  ["Checks", "Your own test commands. They run after files change."],
  ["Tokens", "How AI use is counted. More agents use more of them."],
  ["Export", "Saves the change on a new branch. Yours stays as it is."],
];

const IDEAS: [typeof Bug, string, string, Start][] = [
  [
    MessageCircleQuestion,
    "Understand a project",
    "One model reads the code and explains it. No files change.",
    {
      size: "quick",
      objective:
        "Explain how this project works: what it does, its main parts and how they fit together. End with the three things a new contributor should know.",
    },
  ],
  [
    Bug,
    "Fix a bug and prove it",
    "One model fixes it, your tests run and a second model reviews.",
    {
      size: "standard",
      write: true,
      objective:
        "Fix this bug and add a test that fails without the fix.\n\nWhat happens: \nWhat should happen: ",
    },
  ],
  [
    Users,
    "Use the best of each",
    "Research, code and review, each by your first choice for that job.",
    {
      size: "full",
      write: true,
      objective: "Add this feature, with tests.\n\nWhat it should do: ",
    },
  ],
];

export default function Guide({
  state,
  navigate,
  begin,
  openSetup,
}: {
  state: AppState;
  navigate: (page: Page) => void;
  begin: (start: Start) => void;
  openSetup: () => void;
}) {
  return (
    <div className="guide">
      <Checklist state={state} navigate={navigate} />

      <article>
        <h2>How a run works</h2>
        <ol className="stations">
          {STATIONS.map(([title, text]) => (
            <li key={title}>
              <strong>{title}</strong>
              <small>{text}</small>
            </li>
          ))}
        </ol>
      </article>

      <h2>Try one of these</h2>
      <div className="ideas">
        {IDEAS.map(([Icon, title, text, start]) => (
          <button
            type="button"
            key={title}
            className="idea"
            onClick={() => begin(start)}
          >
            <Icon />
            <b>{title}</b>
            <small>{text}</small>
          </button>
        ))}
        <button
          type="button"
          className="idea"
          onClick={() => navigate("repository")}
        >
          <CircleDot />
          <b>Start from a GitHub issue</b>
          <small>Pick an open issue on the Repository page.</small>
        </button>
      </div>

      <article>
        <h2>Words you will see</h2>
        <dl className="words">
          {WORDS.map(([word, meaning]) => (
            <div key={word}>
              <dt>{word}</dt>
              <dd>{meaning}</dd>
            </div>
          ))}
        </dl>
      </article>

      <div className="guide-foot">
        <button type="button" onClick={openSetup}>
          Run setup again <ArrowRight />
        </button>
        <a
          className="btn"
          href="https://github.com/LaithAltawil/Centrale/issues/new/choose"
          target="_blank"
          rel="noreferrer"
        >
          Report a problem <ExternalLink />
        </a>
      </div>
    </div>
  );
}
