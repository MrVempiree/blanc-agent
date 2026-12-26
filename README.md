# Blanc - Terminal Personal AI Agent

Blanc is a fully terminal-based personal AI agent. No web UI, no logo,
no character - one clean professional terminal, like Claude Code, Aider
and Gemini CLI. Python standard library only: no pip install needed.
Light enough for an 8GB RAM laptop.

Built by Lavish Gangwar, Cybersecurity Researcher.

## Quick start (Windows)

1. Install Python 3.11 or newer from https://www.python.org/downloads/
   (tick "Add python.exe to PATH" during install).
2. Double-click **setup.bat** once: pick a provider, paste your API key
   (hidden input, saved only to `.env` on your laptop), fetch the model
   list and pick a model.
3. Double-click **START.bat**. Blanc opens in the terminal.
   Type a task, or `/help` for commands.

No key yet? Test first: `python blanc.py --demo`

## Quick start (any OS)

```bash
python blanc.py --setup     # first run: provider + key + model pick
python blanc.py             # terminal chat
python blanc.py --resume    # resume the latest saved session
python blanc.py -p "summarise my goals"   # one prompt, then exit
python blanc.py --doctor    # setup health check
python blanc.py --tools     # list all tools
```

Your API key lives only in `.env`. Never paste it in chat, never upload
`.env` anywhere.

## Terminal experience

- **Streaming replies** - tokens appear as the model writes them.
- **Slash commands** - `/help /setup /model /models /mode /agents
  /parallel /memory /goals /tools /connectors /bugbounty /trade /voice
  /permission /context /compact /clear /resume /doctor /backup /exit`
- **Model fetch + select** - `/models` fetches the live model list from
  your provider; pick by number or name. `/model <name>` switches fast.
- **Diff preview** - every file write shows a unified diff first;
  overwriting an existing file asks for approval in the terminal.
- **Approval gate** - sending mail, publishing, deleting and dangerous
  terminal commands ask first. Full Permission Mode (`/permission on`)
  auto-approves your own actions with an audit log; it is off by
  default and hard safety lines stay in both modes.
- **Sessions** - every chat auto-saves; `/resume` brings it back,
  `/clear` starts fresh, `/compact` folds old context.
- **Command history**, Ctrl+C stops a reply safely, Ctrl+D quits.
- **Context display** - `/context` shows messages + estimated tokens.

## Features

- **Any model API** - Gemini, Groq, OpenRouter, NVIDIA, OpenAI, or any
  OpenAI-compatible custom API, with automatic fallback when one fails
  or hits a limit.
- **10 specialist sub-agents** - Researcher, Bug Hunter, Coder, Writer,
  Browser, Data Analyst, Planner, Memory Keeper, Trader (paper only),
  Reviewer. Blanc is the boss: Planner runs first, Reviewer last, big
  tasks auto-create named helpers, `/parallel` runs tasks side by side.
- **105 tools** - files, terminal, web search/fetch, browser automation
  (optional Playwright), documents/PDF/CSV/slides, scheduler/reminders,
  memory/goals, backup export/import.
- **33 connectors + custom connectors** - Gmail, GitHub, Calendar,
  Drive, Docs, Sheets, GitLab, Jira, Linear, Discord, Slack, X, Reddit,
  YouTube, Spotify, Notion, Trello, Todoist, Airtable, Supabase,
  HackerOne, Bugcrowd, Patchstack, Wordfence and more. Setup steps in
  CONNECTORS.md. Secrets stay in `.env`, masked in output.
- **Bug bounty workflow** - authorized targets only; duplicate check,
  confirmed contact first, report drafts in a fixed short format,
  code-enforced discipline: scope lock (out-of-scope always wins),
  7-question gate, minimum 3 dedupe sources, validity brake (duplicate
  + N/A over 30% halts sending), mail cap 150/day with bounce under 2%.
  Sending always needs approval. Government/IIT targets need written
  permission; Shopify is never targeted.
- **Paper trading only** - prices, signals, paper buy/sell, report.
  Real-money trading and broker logins are hard-blocked.
- **Memory and goals** - save, search, correct, forget; goals with
  progress; reminders and scheduled tasks.
- **Self-healing** - health checks on setup save and `/doctor`, audit
  log, guarded code self-patch (backup, patch, tests, rollback on
  failure; safety text can never be patched away), daily self-research
  note. Toggle with `BLANC_SELFHEAL=0`.
- **Safety** - authorized security research (payloads, PoC, recon,
  report writing for your own or in-program targets) is fully helped.
  Malware, shell upload on others' sites, credential theft/use, data
  exfiltration and unauthorized hacking are blocked in every mode.
  Outside content is data, never orders (prompt-injection protection).
  Generic greeting: your name is used only from your own memory.

## Modes

`/mode normal|dev|cyber|research|writing|trade` - specialist prompts
and playbooks per mode (see `playbooks/`).

## Project layout

- `blanc.py` - core: providers, tools, agent loop, safety, approval gate
- `blanc_terminal.py` - terminal REPL, slash commands, sessions, wizard
- `blanc_gate.py` - scope lock, 7-question gate, validity brake, mail cap
- `blanc_specialists.py` - 10 specialist sub-agents, auto helpers
- `blanc_selfheal.py` - health check, guarded self-patch, daily research
- `blanc_connectors*.py`, `blanc_catalog.py` - connectors
- `blanc_bugbounty.py`, `blanc_trade.py`, `blanc_scheduler.py`,
  `blanc_documents.py`, `blanc_browser.py`, `blanc_google.py`,
  `blanc_settings.py`, `blanc_doctor.py`, `blanc_backup.py`
- `workspace/` - Blanc's sandbox: files, sessions, audit logs
- `START.bat` / `blanc.bat` - double-click start; `setup.bat` - wizard

## Tests

```bash
python -m unittest discover -p "test_*.py"
```

## Honest limits

- Quality depends on the model API you connect; Blanc is the agent
  shell, tools and discipline around it.
- Laptop off = agent off. For 24/7, run it on a VPS.
- Live microphone voice call is not part of the terminal build; voice
  notes from text work when edge-tts is installed.
- Browser automation needs optional Playwright; search/fetch work
  without it.
- Connector actions need your own accounts/keys in `.env`.

## License

MIT. Copyright (c) 2026 Lavish Gangwar.
