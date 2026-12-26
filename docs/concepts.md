# Concepts

The few ideas you need to use Centrale, in plain words.

## The core

| Term | Meaning |
| --- | --- |
| **Model** | The AI itself, such as Claude, GPT or Gemini |
| **Tool** | The program that runs a model on your computer, such as Claude Code, Codex, Antigravity or OpenCode |
| **Harness** | The program around the tools. It decides who does what, with which permissions, and what counts as done. Centrale is a harness |
| **Strengths** | Your order of preferred models for each kind of work. Agents set to Auto follow it |
| **Agent** | A role, such as reviewer, with instructions and a model |
| **Run and step** | A run is one goal. Each step is one job in it, done by one agent |

## Shared knowledge

| Term | Meaning |
| --- | --- |
| **Context** | Everything a model can see when it answers. If something is not in it, the model does not know it |
| **Brief** | The part of the context that is the same for every step: the goal, rules, project guide and saved notes |
| **Handover** | Short notes a model leaves for the steps after it |

## Cost

| Term | Meaning |
| --- | --- |
| **Token** | A small piece of text. Usage is measured in tokens, both sent and received |
| **Prompt cache** | A vendor can reuse the start of an earlier request at a lower price. A **hit** was reused and a **miss** was not. Caches are not shared between models |
| **API key or subscription** | A key charges for what you use. A subscription has a fixed price and limits. See the [provider policy](provider-policy.md) for what Centrale supports |

## Trust

| Term | Meaning |
| --- | --- |
| **Check** | A command such as `pytest`, run by Centrale itself. A step fails if its check fails, whatever the agent says |
| **Verdict** | A reviewer's answer: approve, or ask for changes. An unclear answer never counts as approval |
| **Prompt injection** | Instructions hidden in a file, page or issue to trick a model. This is why permissions are enforced in code |

## Git

| Term | Meaning |
| --- | --- |
| **Worktree** | A separate folder for a copy of your code. Each step gets its own, so your folder is not touched |
| **Branch** | A separate line of work. Exports always go to a new one |
| **Draft pull request** | A proposed change on GitHub, marked as not ready to merge |
