# Aina Hack 2026

The framing of the project is to help people interact with the public administration using agentic systems. The key aspects are:

- Guaranteeing safe and secure access to private data. We want to design a password manger-like vault where users store their personal data (potentially with expiry dates and other tools) and then an MCP to give models access to this information without having this info appear on their context.
- Making interactions with the administration impersonal, unbiased and democratic.
- Finding the bureaucratic processes and being able to interact with the agent to find the right process.
- (Optional) Add speech to the equation.


## Workflow

- Each person works on separate branches, main should be used as prod.
- Commits should be granular.
- Use the issues skill to interact with the repository and ensure the task is not being worked on first.
- We should create a plan before implementing each issue.
- Once an issue (or collection of) is implemented, a PR should be requested.
- Merging is done only by the agent the user names as merger, with `make land PR=<n>` (`scripts/land.sh`): it merges main into the PR branch, runs `make test` + `make lint`, merges only if green, and clears the closed issues' labels. On a conflict it stops: resolve (keep both sides unless they truly clash), commit, push, rerun. Land stacked PRs base-first. The merger updates PR branches directly instead of asking authors.


## Running

- `make setup` once, then `make dev` (backend :8000 + frontend :5173; `make dev-mock` adds the extension mock form on :8080; `make desktop-full` adds the Electron shell too). `make help` lists everything.
- `make test` and `make lint` before opening a PR.
- Debugging: VS Code launch configs in `.vscode/` ("Full stack" compound). Design and contracts: `design/architecture.md`.
