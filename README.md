<p align="center"><img src="assets/blanc-banner.svg" alt="Blanc — your own personal AI agent" width="100%"/></p>

# Blanc — Your Own Personal AI Agent

**Blanc is an open-source personal AI agent that runs on your own laptop or VPS.**
Bring any model API you like — Gemini, Groq, OpenRouter, OpenAI, NVIDIA, or any
OpenAI-compatible endpoint — and Blanc becomes your agent for coding, research,
writing, authorized bug bounty, documents, memory, goals, scheduling, voice
calls, and paper trading. Your keys stay in your own `.env` file. Nothing is
sent anywhere except the model provider you choose.

<p align="center"><img src="assets/blanc-character.svg" alt="Blanc character" width="220"/></p>

## Why Blanc?

- **Any model, your choice** — connect one provider or many. Blanc fetches the
  live model list from your provider so you pick a model from a dropdown, and
  automatically falls back to the next provider when one hits its limit.
- **A team, not a chatbot** — Blanc coordinates specialist sub-agents
  (Researcher, Bug Hunter, Coder, Writer, Browser, Data Analyst, Planner,
  Memory Keeper, Trader, Reviewer) and creates temporary helper agents on its
  own when work gets big. Small work it answers directly.
- **Real tools** — terminal and files in a safe workspace, browser search and
  page reading, documents and PDFs, reminders and recurring jobs, background
  work, and parallel tasks.
- **Memory that lasts** — short and long-term memory with corrections, goals
  with progress and next steps, projects that group chats, files, and memories.
- **33 built-in connectors + your own** — Gmail, Google Calendar/Drive/Docs,
  GitHub, GitLab, Telegram, WhatsApp (official Cloud API), Discord, Slack, X,
  Notion, HackerOne, Bugcrowd, Patchstack, Wordfence, and more, plus a custom
  connector builder for any API.
- **Voice call** — talk to Blanc in the web app with browser speech
  recognition and speech synthesis, in Hindi or English.
- **Light by design** — Python standard library core, no heavy install, runs
  well on an 8GB RAM laptop.

## Bug bounty, with discipline

Blanc carries a full authorized bug-bounty method:

- Contact first, deep recon and testing checklist, confirm before reporting
- Only confirmed, genuinely harmful **Medium / High / Critical** findings count
- A **7-question validation gate** before any report is drafted, duplicate
  checks before sending, and a **validity brake** that stops sending when
  N/A + duplicate results climb
- Mail discipline: at most **150 mails per day** in total, bounce rate kept
  under **2%**, small spaced batches, verified contacts only, anti-spam format
- Short plain-text reports with a direct bounty/reward ask (PayPal or crypto)
- Authorized targets only. No government/IIT testing without the owner's
  written permission. No unauthorized hacking, malware, shell upload, or
  credential theft — those lines stay hard in every mode.

## Safety

- **Approval gate on by default** — Blanc asks before actions that change
  things. **Full Permission Mode** is an explicit toggle (off by default) for
  your own machine, with an audit log. Hard safety lines remain in both modes.
- **Paper trading only** — real-money trading and broker logins are blocked.
- **Secrets stay local** — keys live only in your `.env` or settings, masked
  in the UI, never printed or logged. Never paste an API key into a chat.
- The web app binds to `127.0.0.1` by default; LAN access requires a PIN, and
  public hosting should sit behind HTTPS (see `VPS-DEPLOY.md`).

## Quick start

Requirements: Python 3.10+. Core needs no `pip install`.

```bash
git clone https://github.com/MrVempiree/blanc-agent.git
cd blanc-agent
cp .env.example .env   # then paste YOUR key into .env yourself
python blanc.py --ui
```

Open http://127.0.0.1:8765 — add your provider key in Settings, click
**Fetch models**, pick a model, Save, and Test. Then just talk to Blanc.

Windows: double-click `setup.bat`, then `start-blanc.bat`.

Terminal chat: `python blanc.py` · Health check: `python blanc.py --doctor` ·
Tool list: `python blanc.py --tools` · Telegram: `python blanc.py --telegram`

Free keys to start: [Gemini](https://aistudio.google.com/apikey),
[Groq](https://console.groq.com/keys),
[OpenRouter](https://openrouter.ai/keys). One key is enough; add more for
automatic fallback.

## What's inside

| Area | Details |
|---|---|
| Brain | Provider fallback, model fetching, plan → verify → claim reasoning |
| Sub-agents | 10 specialists + auto-created helpers, parallel runs, Reviewer check |
| Tools | 105 tools: files, terminal, browser, search, documents, scheduler |
| Connectors | 33 built-in + unlimited custom, masked secrets, Test button |
| Memory | SQLite memory, corrections, goals, projects, global search |
| Voice | Web voice call, Hindi/English, interrupt, mode switching |
| Bug bounty | Gate, dedupe, validity brake, mail cap, tracker, report format |
| Trading | Paper trading only, real trades hard-blocked |
| Deploy | Laptop, Telegram, WhatsApp Cloud API, VPS guide included |

## Tests

443 tests cover the core, connectors, voice, safety, bug bounty, model
fetching, scheduler, sub-agents, and documents.

```bash
python -m unittest discover -p "test_*.py"
```

## Honest limits

- Blanc's intelligence depends on the model you connect. A stronger model
  makes a stronger Blanc.
- The web version has no terminal/computer control; that lives in the
  laptop/VPS install in this repo.
- 24/7 running needs a VPS or an always-on machine. See `VPS-DEPLOY.md`.
- Some connectors need your own OAuth/app setup before they go live;
  `CONNECTORS.md` explains each one.

## Author

Built by **Lavish Gangwar** (Cybersecurity Researcher) —
[GitHub](https://github.com/MrVempiree) · [X](https://x.com/MrVempiree)

## License

MIT — use it, fork it, make it yours. See `LICENSE`.
