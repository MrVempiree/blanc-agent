# Terminal agent research note

What the best terminal AI agents share, and what Blanc took from each:

- **Claude Code / Codex CLI / Gemini CLI** - one command starts a REPL in
  your project; slash commands (`/help`, `/model`, `/clear`, `/compact`,
  `/resume`, `/memory`, `/mcp`); Ctrl+C interrupts, Ctrl+D exits; approval
  modes from plan/read-only to auto-approve; session resume after closing
  the terminal; headless one-shot prompt mode for scripts.
  Blanc took: slash command set, Ctrl+C safe stop, `/resume`, `/compact`,
  `/permission on|off`, `-p` headless prompt.
- **Aider** - any-model support, diff-first file edits, git-friendly
  workflow, architect/editor split, chat history restore.
  Blanc took: any OpenAI-compatible model + fallback chain, diff preview
  before every file write, planner-first/reviewer-last sub-agents.
- **OpenHands CLI / goose** - tool approval per action, MCP/connectors,
  sub-agent delegation, visible tool calls.
  Blanc took: in-terminal approval gate with audit log, 33 connectors +
  custom connectors, 10 specialist sub-agents + auto helpers, tool/result
  lines in the terminal.
- **All of them** - streaming replies (tokens appear as they arrive),
  context/token usage display, command history, clean text UI with no
  decoration getting in the way.
  Blanc took: SSE streaming with fallback, `/context` token estimate,
  readline history, plain professional terminal - no web UI, no logo,
  no character.
