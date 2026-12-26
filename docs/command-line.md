# Command line

Start runs from a terminal or CI. They use the same engine, checks and database as the app, so they show up in the app later.

Close the app first. Only one program can use the database at a time.

## Start

From source, in the `backend` folder:

```sh
python -m app.cli list
python -m app.cli run "Fix the login bug" --project /path/to/repo --agent agent-developer --allow-write
```

The installed app has the same commands in its `centrale-backend` program, inside the install folder: `centrale-backend cli list`.

Centrale shows the plan and asks before it starts. Without a terminal, add `--yes`.

## Commands

| Command | What it does |
| --- | --- |
| `list` | Projects, agents, teams and recent runs |
| `show RUN` | One run |
| `run "objective"` | Start a run and wait for it |

Options for `run`:

| Option | Meaning |
| --- | --- |
| `--agent ID` or `--team ID` | Who does the work. One is required |
| `--project ID` or `--project FOLDER` | A saved project, or a repository folder. A saved project also brings its setup command and checks |
| `--reviewer ID` | A second agent reviews the work of `--agent` |
| `--fix-rounds 0-3` | How often to fix what the review asks for |
| `--allow-write` | Let agents edit files, in a separate copy of the repository |
| `--skill ID` | Add a skill. May be repeated |
| `--export BRANCH` | If the run passes, save the changes to a new branch |
| `--yes` | Start without asking |

Every command also takes `--json` (one JSON object on stdout, everything else on stderr) and `--data-dir FOLDER`.

A step that waits for approval is never approved by `--yes`. Without a terminal it is rejected. Ctrl+C cancels the run.

## Exit codes

| Code | Meaning |
| --- | --- |
| 0 | Completed, and the review (if any) approved |
| 1 | Failed, changes requested, or the branch could not be saved |
| 2 | Wrong usage, or not confirmed |
| 3 | The database is in use |
| 130 | Cancelled |

## Where the data is

From source: `.centrale/data.db` in the Centrale folder. Installed app: see [installation](installation.md). To use the installed app's runs from source, pass its folder with `--data-dir`.

## CI

This GitHub Actions job uses an API key stored as the secret `OPENAI_API_KEY`. Replace `OWNER/centrale` with the Centrale repository you use.

```yaml
name: centrale
on:
  workflow_dispatch:
    inputs:
      objective:
        description: What to do
        required: true
permissions:
  contents: write
jobs:
  run:
    runs-on: ubuntu-latest
    env:
      OPENAI_API_KEY: ${{ secrets.OPENAI_API_KEY }}
    steps:
      - uses: actions/checkout@v4
        with:
          path: project
          persist-credentials: false
      - uses: actions/checkout@v4
        with:
          repository: OWNER/centrale
          path: centrale
          persist-credentials: false
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - uses: actions/setup-node@v4
        with:
          node-version: "22"
      - run: pip install -r centrale/backend/requirements-runtime.txt
      - run: npm install -g @openai/codex@0.180.0
      - run: printenv OPENAI_API_KEY | codex login --with-api-key
      - name: Run Centrale
        working-directory: centrale/backend
        env:
          OBJECTIVE: ${{ inputs.objective }}
        run: >
          python -m app.cli run "$OBJECTIVE"
          --project "$GITHUB_WORKSPACE/project"
          --agent agent-developer --reviewer agent-code-reviewer --fix-rounds 1
          --allow-write --yes --export centrale/run-${{ github.run_id }}
          --data-dir "$RUNNER_TEMP/centrale"
      - name: Push the branch
        working-directory: project
        env:
          GH_TOKEN: ${{ github.token }}
        run: |
          gh auth setup-git
          git push origin centrale/run-${{ github.run_id }}
```

A new CI database has no saved projects, so no checks run. Run your tests in a later step.
