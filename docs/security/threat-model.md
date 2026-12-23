# Threat model

## Scope and assets

Centrale is a single-user local orchestration UI and FastAPI backend. Assets include repository contents, objectives, reference knowledge, agent outputs, configuration, run history, provider credentials and host integrity. Use only trusted, non-sensitive repositories and inputs.

## Entry points and boundaries

The launch scripts bind to 127.0.0.1. HTTP endpoints expose state, configuration edits, skill import/export, previews and run submission and decisions. WebSocket connections receive refresh notifications. Host and same-origin checks reduce browser-origin attacks. Requests without an Origin can be accepted. There is no user authentication or authorization. Any local process with access to the port can use the API. Do not expose it to a network.

Objectives, imported Markdown, configuration, repository files and prior model outputs can contain hostile instructions. Treat them as untrusted data. Planning resolves skills and budgets in Python. Prompt instructions cannot guarantee model behavior. Skills are prompt content and imported scripts are not executed by Centrale.

## Workspace and provider access

A selected repository must be an absolute local Git root. The backend pins a commit and creates temporary detached worktrees. It rejects tracked links, submodules, configured checkout filters and certain credential-like paths. Worktrees share Git metadata. Filename checks cannot detect secrets embedded in ordinary files. Uncommitted files are not included. Local Git configuration and the installed Git binary remain trusted.

Codex is invoked with a read-only sandbox and disabled shell, web and delegation features. Antigravity CLI uses plan mode and deny settings for writes, commands, MCP and URLs. These are provider controls, whose behavior depends on the installed CLI and version. They do not establish a general OS security boundary. Deep Code automation and Claude execution are blocked. The managed Deep Code interactive terminal operates separately with its own permissions. Do not rely on prompts or deny lists to protect sensitive data.

Run approval explicitly acknowledges sharing objectives and context with selected providers. Prompts can include skills, knowledge and previous task results. CLI tools may read accessible repository data and transmit it to their service. Use synthetic or non-sensitive content only. Native CLI login manages credentials outside Centrale. The backend probes login or model availability and does not read login credential files. It filters some environment variables and redacts some output patterns, which cannot guarantee secret removal.

## Storage and privileged operations

SQLite defaults to .centrale/data.db and can be redirected with CENTRALE_DB. It stores configuration and run data locally, including prompts and results. No application-level encryption or access control is provided. Protect the host account, database, backups and CLI credential stores with OS permissions. Do not assume directory mode settings enforce Windows ACLs.

The backend launches native CLI and Git processes with argument arrays, creates and removes worktrees, and writes local records. Installed binaries, local users, repository metadata and the host environment are trusted. Process cancellation and output limits reduce resource exposure. They do not prevent all denial of service or provider-side costs. Review budget handling and unknown usage explicitly when changing execution logic.

## Downloads and advice

Managed CLI downloads are opt-in and stored under the current OS user. The installation service uses a fixed npm registry with install scripts disabled or the Antigravity manifest with SHA-512 verification. It trusts the vendor endpoints, package maintainers and local Node installation. Interactive setup launches only managed executables. Diagnostics and supported automated execution can fall back to system tools found through PATH. Protect PATH and the runtime directory.

Project rules apply to runs bound to that project. Saved workspaces require a matching project. Local administrators and API clients can still edit the configuration. Model-based team advice sends the roster, objective, scoped rules and active skills through the selected provider. Local matching needs no provider. Review all suggested duties before use.

## Residual risks

Local malware, compromised CLIs, malicious Git repositories, prompt injection and provider data retention remain risks. Provider-side isolation and service handling depend on the provider. No claim of isolation from hostile local processes is made. For higher assurance, use OS-level isolation and independently verify the installed CLI's restrictions.
