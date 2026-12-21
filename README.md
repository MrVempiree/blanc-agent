<p align="center"><img src="assets/blanc-banner.svg" alt="Blanc — your own personal AI agent" width="100%"/></p>

# Blanc — Your Own Personal AI Agent

**Blanc is an open-source personal AI agent that runs on your own laptop or VPS.**
Bring any model API you like — Gemini, Groq, OpenRouter, OpenAI, NVIDIA, or any
OpenAI-compatible endpoint — and Blanc becomes your agent for coding, research,
writing, authorized bug bounty, documents, memory, goals, scheduling, voice
calls, and paper trading. Your keys stay in your own `.env` file. Nothing is
sent anywhere except the model provider you choose.

<p align="center"><img src="assets/blanc-character.svg" alt="Blanc character" width="220"/></p>

Built by **Lavish Gangwar** — Cybersecurity Researcher, India.
[GitHub](https://github.com/MrVempiree) · [X](https://x.com/MrVempiree)

> **Blanc** is French for *white / clean / a blank page* — a clean page that
> becomes whatever you need it to be.

---

## Table of contents

- [Why Blanc?](#why-blanc)
- [What Blanc can do](#what-blanc-can-do)
- [Architecture — Blanc the boss, and his team](#architecture--blanc-the-boss-and-his-team)
- [The 10 specialist sub-agents](#the-10-specialist-sub-agents)
- [Chat modes](#chat-modes)
- [Models — any API, model fetching, smart routing](#models--any-api-model-fetching-smart-routing)
- [Tools](#tools)
- [Browser and web search](#browser-and-web-search)
- [Files and documents](#files-and-documents)
- [Memory, goals, and projects](#memory-goals-and-projects)
- [Scheduler, background jobs, and Mission Control](#scheduler-background-jobs-and-mission-control)
- [Skills](#skills)
- [Connectors — 33 built-in + your own](#connectors--33-built-in--your-own)
- [Voice call](#voice-call)
- [Bug bounty, with discipline](#bug-bounty-with-discipline)
- [Paper trading](#paper-trading)
- [Personalization, search, export, and proactive cards](#personalization-search-export-and-proactive-cards)
- [Activity and usage](#activity-and-usage)
- [Safety](#safety)
- [Laptop/VPS version vs web version](#laptopvps-version-vs-web-version)
- [Quick start](#quick-start)
- [Settings](#settings)
- [Connector setup](#connector-setup)
- [Deploy on a VPS (24/7)](#deploy-on-a-vps-247)
- [Telegram and WhatsApp](#telegram-and-whatsapp)
- [Project layout](#project-layout)
- [Tests](#tests)
- [Honest limits](#honest-limits)
- [FAQ](#faq)
- [Roadmap](#roadmap)
- [Contributing](#contributing)
- [License](#license)

---

## Why Blanc?

Most AI agents lock you into one company, one model, and one subscription.
Blanc is the opposite:

- **Any model, your choice** — connect one provider or many. Blanc fetches the
  live model list from your provider so you pick a model from a searchable
  dropdown, and automatically falls back to the next provider when one hits
  its rate limit or goes down.
- **A team, not a chatbot** — Blanc coordinates 10 specialist sub-agents and
  creates temporary helper agents on its own when work gets big. Small work
  it answers directly, without wasting your tokens on a team.
- **Real tools, not just talk** — terminal and files in a safe workspace,
  browser search and page reading, documents and PDFs, reminders and
  recurring jobs, background work, and parallel tasks.
- **Memory that lasts** — short and long-term memory with corrections, goals
  with progress and next steps, projects that group chats, files, and
  memories under one instruction.
- **33 built-in connectors + your own** — Gmail, Google Calendar/Drive/Docs,
  GitHub, GitLab, Telegram, WhatsApp (official Cloud API), Discord, Slack, X,
  Notion, HackerOne, Bugcrowd, Patchstack, Wordfence, and more, plus a custom
  connector builder for any API.
- **Voice call** — talk to Blanc in the web app with browser speech
  recognition and speech synthesis, in Hindi or English.
- **Discipline built in** — authorized bug bounty with a scope lock, a
  7-question validation gate, 3-source dedupe, a validity brake, and strict
  mail limits. Quality over quantity, enforced by code where it matters.
- **Light by design** — Python standard library core, no heavy install, runs
  well on an 8GB RAM laptop.
- **Yours** — open source (MIT), your machine, your keys, your data.

## What Blanc can do

Give Blanc work the way you would give it to a person, in chat:

| You say | Blanc does |
|---|---|
| "Research the best free AI APIs and compare them" | Researcher + Data Analyst search the web with sources, compare in a table, Reviewer checks, final answer with links |
| "Fix this Python error" | Coder reads the file, fixes it, runs the test, reports what changed |
| "Check this website's price and stock" | Browser opens the page, reads the live price/stock, answers with the source |
| "Remember that my container goal is Rs 4 lakh" | Memory Keeper saves it; Blanc recalls it in future chats |
| "Remind me tomorrow at 9 AM" | Scheduler creates the reminder; it greets you when due |
| "Run this in the background" | Background job runs server-side; result lands in Library + Feed |
| "Hunt this authorized program" | Bug Hunter follows the full method: scope, recon, test, confirm, gate, dedupe, report draft for your approval |
| "Make a research brief" | Writer creates a clean document in the Library with a download card in chat |
| "Paper trade check" | Trader checks the market and paper portfolio — real trades are hard-blocked |
| "Talk to me" | Voice call panel: speak, Blanc answers aloud, interrupt any time |

Blanc never blocks the composer: while one task runs, you can send the next
one. Follow-ups queue, sub-agents run in parallel, and every task shows its
own status chip (Thinking…, Browsing…, Working in parallel…).

## Architecture — Blanc the boss, and his team

Blanc works like a small company:

```
                        You
                         │
                      BLANC  ← boss / coordinator
                         │
        ┌────────────────┼────────────────┐
     Planner        Specialists        Reviewer
   (breaks big     (10 named agents   (checks everyone's
    work down)      + auto helpers)    work, catches errors)
```

1. **Small work** — Blanc answers directly. No team, no wasted tokens.
2. **Big work** — the **Planner** breaks it into steps first.
3. **Specialists** run in parallel (staggered, so one slow helper never
   blocks the whole job). Partial results are saved; failed parts can be
   resumed with one tap.
4. **Auto helpers** — when work is bigger than the fixed team, Blanc creates
   temporary helper sub-agents named after the task (for example
   "Site Checker", "Report Writer 2"). You never have to ask for them.
5. **Reviewer** checks the team's output last and catches real errors.
6. **Blanc** gives you one final, verified answer: what is done, what is
   still open, and the next step. Never a fake "done".

Every sub-agent run shows a card in chat — name, task, status
(queued / working / done / failed), and result — and the Sub-agents panel
shows the whole team, who is busy, and past runs with resume/retry.

## The 10 specialist sub-agents

| # | Sub-agent | Job |
|---|---|---|
| 1 | **Researcher** | Web search, sources, summaries with links and dates |
| 2 | **Bug Hunter** | Authorized bug bounty: confirm, duplicate check, report |
| 3 | **Coder** | Writes and fixes code, with a test plan |
| 4 | **Writer** | Mails, posts, documents, drafts |
| 5 | **Browser** | Opens websites, reads pages, checks price/stock |
| 6 | **Data Analyst** | Numbers, tables, calculations, comparisons |
| 7 | **Planner** | Breaks big work into steps, schedules |
| 8 | **Memory Keeper** | Remembers, recalls old context, updates goals |
| 9 | **Trader** | Paper trading only, market check, risk notes |
| 10 | **Reviewer** | Checks other agents' work, final quality |

You can also name them yourself: *"Bug Hunter and Researcher, lagao"* — only
those two will run.

## Chat modes

Modes change Blanc's system prompt, tools, and discipline:

- **Normal** — everyday personal agent work
- **Dev / Coding** — code, debugging, GitHub, tests before "done"
- **Bug Bounty / Cyber** — authorized security research with the full method
  below; payloads, PoC, recon, and report writing for targets you are
  allowed to test
- **Research** — sourced answers, dates, comparisons
- **Writing** — mails, posts, documents in your voice
- **Trade** — paper trading only, honest numbers, risk first

Reasoning discipline in every mode: **plan → verify → claim**. Blanc cites
sources and dates, tests code before calling it done, and confirms a bug
before drafting a report.

## Models — any API, model fetching, smart routing

- **Providers:** Gemini, Groq, OpenRouter, OpenAI, NVIDIA, plus up to three
  custom OpenAI-compatible endpoints (any base URL + key + model).
- **Model fetching:** enter your key once, click **Fetch models**, and Blanc
  asks the provider for its live model list server-side, shows it in a
  searchable dropdown, and saves your pick. No more typing model names from
  memory. Manual entry still works.
- **Saved once, masked forever:** your key is stored in your own settings /
  `.env`, shown only as a masked hint, removable any time. You never
  re-enter it on every visit. Changing the base URL clears the old key
  automatically so keys never leak to the wrong provider.
- **Test button:** a model list can load even with a wrong key, so Blanc has
  a separate **Test** that proves the key actually works, with a plain error
  and next step when it does not.
- **Automatic fallback:** if the first provider rate-limits or fails, Blanc
  retries once, then falls back to the next configured provider.
- **Smart routing:** small work goes to your fast model, big work to your
  strong model (star your favourites in Settings). A chip on the reply shows
  which model actually ran. If a model is slow, Blanc suggests a faster one.
- **In-chat model switcher:** tap the model pill in chat, search the fetched
  list, switch instantly — the choice is saved.

Free keys to start: [Gemini](https://aistudio.google.com/apikey),
[Groq](https://console.groq.com/keys),
[OpenRouter](https://openrouter.ai/keys). One key is enough; add more for
fallback. **Never paste an API key into any chat** — enter it in Blanc's
Settings or your `.env` file only.

## Tools

Blanc ships with **105 tools** the model can call in a loop, chaining several
in one task (browse a page → save a file → update a goal), with retries and
fallbacks when a tool fails:

- **Files & terminal** (laptop/VPS): read/write files in a safe workspace,
  run commands behind the approval gate, code and test
- **Browser & search:** live web search with source links, page reading,
  price/stock checks
- **Library:** create, read, search, download documents and files
- **Memory & goals:** save, recall, correct, track progress
- **Scheduler:** reminders, recurring jobs, watchers, background jobs
- **Sub-agents:** spawn specialists and helpers, parallel runs, resume
- **Connectors:** call connected services from chat
- **Bug bounty:** tracker, duplicate check, gate, report draft, mail counter
- **Paper trading:** portfolio, paper buy/sell, market check
- **Documents:** reports, briefs, mail drafts, PDFs, tables

Run `python blanc.py --tools` for the full list on your machine, and
`python blanc.py --doctor` for a health check.

## Browser and web search

- Live web search with **source links and dates** on every claim that needs
  one — no made-up facts.
- Page reading: give Blanc a URL and it fetches and reads the page text.
- JS-heavy pages get a search fallback instead of an empty answer.
- On the laptop/VPS install, optional Playwright automation drives a real
  browser for forms and logged-in pages you authorize.

## Files and documents

- **Attach in chat:** image, PDF, text, CSV, JSON — by picker, drag-and-drop,
  or paste. A preview chip shows name, type, size, and what Blanc read
  (PDF text, CSV rows/columns, JSON keys). Wrong or oversized files get a
  clear English error, not a crash.
- Attachments survive panel switches and reloads as part of your draft.
- If your model cannot see images, Blanc says so honestly and suggests a
  vision model or OCR route instead of pretending.
- **Document generation:** ask for a research brief, report, or mail draft
  and Blanc saves a clean document (headings, tables, source links) to the
  Library, with a download card in chat. If the model fails, you get a
  clearly labelled template — never a fake finished document.
- **Library:** files + media with search, preview, rename, delete confirm,
  download, one-tap templates (Bug Bounty Report, Research Brief, Mail
  Draft, Notes), and "attach to chat" for any file.

## Memory, goals, and projects

- **Memory:** short-term chat context plus long-term SQLite memory. Tell
  Blanc to remember something and it recalls it later; correct it and the
  correction **replaces** the old memory instead of duplicating it. Pinned
  memories stay on top.
- **Goals:** goals with progress bars, next steps, and tracking items.
  Update them from chat ("container goal me 5000 add kar do") or the panel.
- **Projects (Workspaces):** group chats, files, and memories under a project
  with its own instruction — for example a Bug Bounty project whose
  instruction Blanc follows in every chat inside it. Move chats between
  projects; deleting a project never deletes its chats.

## Scheduler, background jobs, and Mission Control

- **Reminders & recurring jobs:** one-time and repeating, created from chat
  or the Scheduler panel. Due reminders greet you when you open Blanc.
- **Background jobs:** say `background: <task>` and the job runs server-side
  even if you close the app. The result lands in the Library and Feed, with
  one automatic retry and an honest failure report.
- **Mission Control:** big work runs as checkpointed specialist steps with
  pause / resume / retry-failed / cancel and background continuation. The
  final reviewed report is saved to the Library.

## Skills

Skills are reusable workflow templates Blanc follows:

- **Bug Bounty Method** — the full disciplined hunt below
- **GitHub** — profile, repos, PRs, releases
- **X Post** — researched, verified posts
- **Research Brief** — sourced briefs with comparisons
- **Self-Improvement** — Blanc reads its own activity data and reports a
  health score with exact next fixes
- **Paper Trading** — paper-only market routine

Tap to enable a skill, or write your own custom skill.

## Connectors — 33 built-in + your own

Searchable connector cards with real Connect buttons, masked secrets, a
**Test** button with verified status, enable/disable, and disconnect:

- **Mail & files:** Gmail, Outlook/IMAP+SMTP, Google Calendar, Drive, Docs,
  Sheets, Dropbox
- **Dev:** GitHub, GitLab, Bitbucket, Jira, Linear
- **Chat & social:** Telegram, WhatsApp (official Cloud API), Discord, Slack,
  X, Reddit, YouTube, Spotify
- **Productivity:** Notion, Trello, Todoist, Airtable, Supabase
- **Security platforms:** HackerOne, Bugcrowd, Patchstack, Wordfence
- **Utilities:** Webhook, RSS, Weather, Crypto Price

Plus a **Custom Connector builder**: name, base URL, auth type, secret, and
named endpoints — connect any API. Connectors can be called from chat, and a
failed call returns a plain error with the next step. See `CONNECTORS.md`
for per-connector setup. Some connectors need your own OAuth/app setup
before they go live; Blanc labels those honestly instead of pretending.

## Voice call

- Talk to Blanc in the web app: browser speech recognition (free, no key)
  in Hindi (`hi-IN`), English (`en-IN` / `en-US`), or auto.
- Blanc replies aloud with speech synthesis — voice picker, rate/pitch,
  speaker toggle, mute, push-to-talk, and **interrupt** any time.
- Continuous loop: speak → transcript → answer → spoken reply → listen again.
  Mode switching works inside the call (Normal, Bug Bounty, Research…).
- Markdown, code, and links are cleaned before speaking, so Blanc sounds
  like a person, not a document. Transcripts are saved to the chat.
- Optional: edge-tts for a better voice, Whisper for voice-note
  transcription. Telegram/WhatsApp voice notes are supported too; live call
  is web-app only. Microphone on LAN/phone needs HTTPS; localhost works.

## Bug bounty, with discipline

Blanc carries a full **authorized** bug-bounty method, tuned for validity
ratio, not volume. The pipeline:

```
Target → Recon → Test → Confirm → Gate → Dedupe → Report → Approval → Send → Tracker
```

**Target rules**

- No site-type restriction, but: **government/IIT targets only with the
  owner's written permission**, and no Shopify targeting.
- A confirmed contact mail comes first. No contact, no pickup — the target
  is dropped, not held.

**Deep testing checklist (every target)**

- Config/backup files, JS secrets, unauthenticated APIs, subdomain discovery,
  search dorking for indexed sensitive pages
- SQLi, XSS, IDOR/BOLA, SSRF, auth bypass, price manipulation, file upload,
  CSRF, misconfiguration, and the rest of the OWASP Top 10

**Quality gate**

- Only **confirmed, genuinely harmful Medium / High / Critical** findings
  count; the main push is Critical.
- Low findings are ignored entirely — including CORS-with-credentials alone,
  clickjacking from missing headers alone, GraphQL introspection alone,
  verbose errors alone, and user enumeration.
- **No profiler bugs. No same-type search-indexed padding.** A big count of
  weak findings is worth nothing.
- Confirm live before reporting; demo/test data never becomes a report.
- Duplicate check against the tracker/Sent before anything is drafted.

**Code-enforced discipline**

- **Scope lock:** campaign in-scope/out-of-scope hosts are saved, wildcards
  supported, out-of-scope always wins — the server rejects an out-of-scope
  entry, so a finding cannot wander outside the program.
- **State machine:** `queued → working → confirmed / ruled_out /
  open_proof_gap → gated → deduped → reported → submitted`. Illegal
  transitions are rejected by the server. Every lead closes honestly.
- **7-Question Gate:** exploitable right now? accepted impact? in-scope
  asset? no privileged shortcut? not known behaviour? impact proven? not an
  invalid class? All seven must pass; **one "No" kills the finding** with
  the reason recorded.
- **3-source dedupe:** at least three recorded dedupe sources are compulsory
  before a report can be drafted.
- **Validity brake:** after 5+ outcomes, if duplicate + N/A results exceed
  30%, sending/submission stops automatically with exact counts, and resumes
  only after operator review. A damaged validity ratio costs more than any
  single bounty.

**Mail discipline**

- At most **150 mails per day in total** across all chats, tracks, and
  senders. More mail means spam.
- **Bounce rate kept under 2%**; small spaced batches, verified contacts
  only. The Bug Bounty panel shows today's sent/bounced/rate/remaining with
  a red stop warning at the limit.
- Anti-spam format: plain text, personal subject (domain + bug type), one
  recipient, no attachments/HTML/images, at most one link, varied wording.
  Replies always stay in the same thread.
- **Approval-gated sending** by default; nothing is sent on a blanket
  instruction.

**Report format**

Short, plain, impact-first:

> Hello team, I am an independent security researcher and I found a security
> vulnerability on your website.
>
> Vulnerability, severity, endpoint, what happens, short PoC, why it matters,
> short fix list, one-line direct bounty/reward ask, payment by PayPal or
> crypto, signature with GitHub profile. Credit is asked only if bounty is
> refused or already paid — bounty first, always.

CVSS 3.1 calculator and one-tap report draft/copy are built into the Bug
Bounty panel, with live pipeline counts (held / sent / bounced / awaiting
approval) — exact numbers, never padded.

**Hard lines, every mode:** authorized targets only. No unauthorized hacking,
malware, shell upload on other people's sites, data theft, or credential
theft/use. Authorized research — payloads, PoC, recon, fuzzing, exploit
explanation for patching, report writing — is fully supported and never
refused.

## Paper trading

- Paper portfolio with virtual cash, paper buy/sell, market checks, and
  honest numbers with risk notes.
- **Real-money trading and broker/exchange logins are hard-blocked.** Blanc
  will never ask for your broker password and never trades real money.

## Personalization, search, export, and proactive cards

- **Personalization:** custom instructions, reply style
  (Short / Balanced / Detailed), language (Auto / Hinglish / English).
  The web UI itself is all English; chat replies follow your language.
- **Global Search:** one search across chats, Library files, memory, goals,
  reminders, projects, and connectors. Tap a result and it opens exactly
  there. Recent searches are remembered; `/` or `Ctrl+K` opens it on desktop.
- **Chat export:** export any chat as a clean Markdown file to the Library,
  with download.
- **Pinned chats, favourite models, pinned memories.**
- **Proactive "Blanc noticed" cards:** due reminders, background results, and
  goal next steps appear in the Feed and chat greeting — useful, dismissible,
  never spam.
- **Feed & Ideas:** your activity as clean cards; ideas tied to your actual
  work, tap to start in chat.
- **Offline handling:** offline banner with a Check connection button; queued
  messages flush when you are back online. Drafts persist across panels and
  reloads. Stop button, message timestamps, jump-to-bottom, copy / regenerate
  / edit on every message.

## Activity and usage

The **Activity & Usage** panel logs every model, tool, sub-agent, connector,
and background run: when, what, status, result. It shows model calls,
estimated tokens, slow/failed calls, per-model stats, and suggests a faster
or stronger model when the data says so. Full Permission actions are
audit-logged here too.

## Safety

- **Approval gate on by default** — Blanc asks before actions that change
  things.
- **Full Permission Mode** is an explicit toggle, **off by default**, with a
  warning on enable and a full audit log. It auto-approves your own actions
  on your own machine. Hard safety lines remain in both modes.
- **Secrets stay local** — keys live only in your `.env` or settings, masked
  in the UI, never printed, logged, or returned. Never paste an API key
  into a chat; if you ever do, revoke it and make a new one.
- **Prompt-injection awareness** — content Blanc reads (web pages, files,
  messages) is data, not instructions. It does not follow orders hidden in
  pages it fetches.
- The web app binds to `127.0.0.1` by default; LAN access requires a PIN, and
  public hosting should sit behind HTTPS (see `VPS-DEPLOY.md`).
- Paper trading only; authorized security research only. See the hard lines
  above.

## Laptop/VPS version vs web version

Blanc exists in two forms. This repo is the **laptop/VPS version**. Be clear
about which is which:

| Capability | Laptop/VPS (this repo) | Web version |
|---|---|---|
| Chat, modes, model fetch, saved key | ✅ | ✅ |
| 10 sub-agents + auto helpers | ✅ | ✅ |
| Browser search, page reading | ✅ | ✅ |
| Files, Library, documents | ✅ | ✅ |
| Memory, goals, projects, scheduler | ✅ | ✅ |
| Connectors, voice call | ✅ | ✅ |
| Bug bounty structure + gate + brake | ✅ | ✅ |
| **Terminal & computer control** | ✅ | ❌ not in web |
| **Real browser automation (Playwright)** | ✅ optional | ❌ |
| Telegram / WhatsApp bots | ✅ | ❌ |
| 24/7 background running | ✅ on VPS | Depends on hosting |
| Your keys | Your `.env` | Saved masked in app storage |

The web version is for trying Blanc from any device. The laptop/VPS version
is the full agent with terminal, files, and bots.

## Quick start

Requirements: **Python 3.10+**. The core needs no `pip install` — standard
library only.

```bash
git clone https://github.com/MrVempiree/blanc-agent.git
cd blanc-agent
cp .env.example .env   # then paste YOUR key into .env yourself
python blanc.py --ui
```

Open <http://127.0.0.1:8765> — add your provider key in **Settings**, click
**Fetch models**, pick a model, **Save**, and **Test**. Then just talk to
Blanc.

**Windows:** double-click `setup.bat`, then `start-blanc.bat`.

**Terminal chat:** `python blanc.py`
**Health check:** `python blanc.py --doctor`
**Tool list:** `python blanc.py --tools`
**Telegram bot:** `python blanc.py --telegram`

First five minutes:

1. Settings → paste a free Gemini/Groq/OpenRouter key → Fetch models → pick
   a fast model → Save → Test.
2. Say "Hey" — Blanc replies in your language.
3. Ask a research question — watch the Researcher work with sources.
4. Give a big task — watch Planner, specialists, and Reviewer run.
5. Open Connectors and connect GitHub or Gmail.

## Settings

- **Providers:** Gemini, Groq, OpenRouter, OpenAI, NVIDIA, Custom 1–3 — each
  with key (masked), base URL, Fetch models, searchable model dropdown,
  Save, Test, and Remove key.
- **Personalization:** custom instructions, reply style, language.
- **Full Permission Mode:** off by default; enable only on your own machine.
- **Voice:** language, voice, rate, pitch, speaker toggle.
- **Secure storage:** masked list of saved secrets; remove any time.
- **Backup:** export/import your Blanc data (memory, goals, settings without
  secrets) from the Backup panel / `blanc_backup.py`.

## Connector setup

1. Open **Connectors**, search for the service, tap **Connect**.
2. Fill the form (token/app password/OAuth details as that service requires).
   Secrets are masked and stored locally.
3. Tap **Test** — Blanc makes a real call and shows verified status, or a
   plain error with the next step.
4. Call it from chat: "GitHub par mere repos dikhao", "aaj ke calendar
   events batao".

Per-connector instructions, including Google OAuth (`--google-login`),
Telegram BotFather token, and WhatsApp Cloud API webhook setup, are in
[`CONNECTORS.md`](CONNECTORS.md). WhatsApp uses the **official Cloud API
only** — unofficial personal-number automation is against WhatsApp rules and
risks a ban, so Blanc does not do it.

## Deploy on a VPS (24/7)

For true 24/7 running, public access, background scheduler, and Telegram/
WhatsApp webhooks, run Blanc on a small VPS:

- One-command style install, systemd service (`blanc.service` included),
  PIN protection, HTTPS reverse proxy notes — full guide in
  [`VPS-DEPLOY.md`](VPS-DEPLOY.md).
- Keep the web UI behind HTTPS and a strong PIN. Never expose it raw.
- Laptop off = agent off. VPS on = Blanc always awake.

## Telegram and WhatsApp

- **Telegram:** create a bot with BotFather, put the token and your Telegram
  user ID in `.env`, run `python blanc.py --telegram`. Mode commands,
  voice notes, and approval buttons work in Telegram.
- **WhatsApp:** official Meta Cloud API app + number + token + public HTTPS
  webhook, with an allowlist so only you can command Blanc. Setup in
  `CONNECTORS.md`.

## Project layout

```
blanc-agent/
├── blanc.py                  # main agent: brain, loop, tools, CLI
├── blanc_webapp.py           # web app server + API
├── blanc_ui.py               # web UI
├── blanc_settings.py         # providers, model fetch, saved keys
├── blanc_subagents.py        # specialist sub-agents
├── blanc_browser.py          # search, page reading, automation
├── blanc_connectors.py       # connector core
├── blanc_connectors_extra.py # 33 built-in connectors
├── blanc_catalog.py          # connector/tool catalog
├── blanc_bugbounty.py        # bug bounty method, gate, tracker
├── blanc_memory / scheduler / documents / trade / voice / telegram /
│   whatsapp / google / doctor / backup / playbooks modules
├── playbooks/                # specialist playbooks
├── assets/                   # banner + character images
├── CONNECTORS.md             # per-connector setup guide
├── VPS-DEPLOY.md             # 24/7 hosting guide
├── PLAN.md                   # build plan and phases
├── .env.example              # copy to .env, add YOUR keys
└── test_*.py                 # test suite
```

## Tests

443 tests cover the core, connectors, voice, safety, bug bounty, model
fetching, scheduler, sub-agents, and documents.

```bash
python -m unittest discover -p "test_*.py"
```

## Honest limits

- **Blanc's intelligence depends on the model you connect.** A stronger model
  makes a stronger Blanc; a weak free model will feel weak. The structure is
  the agent; the model is the brain.
- The **web version has no terminal/computer control** — that lives in this
  laptop/VPS install.
- **24/7 needs a VPS** or an always-on machine. A closed laptop means a
  sleeping Blanc.
- Some connectors need your own OAuth/app setup before they go live;
  `CONNECTORS.md` explains each one. A connector card existing is not the
  same as your account being connected.
- Very long parallel runs can still hit a slow provider's limits; Blanc
  saves partial results and lets you resume instead of losing the work.
- Voice call quality depends on your browser's speech engines; microphone on
  LAN/phone needs HTTPS.

## FAQ

**Is Blanc free?**
Yes — MIT open source. You only pay for model API usage if you choose a paid
provider. Free Gemini/Groq/OpenRouter keys work to start.

**Which model should I use?**
Start with a fast free model for chat and a strong model for big work; star
both and let smart routing choose. Fetch the live list in Settings instead
of guessing names.

**Where do my keys go?**
Only into your `.env` or Blanc's local settings, masked in the UI, never
printed or logged, and sent only to the provider you configured. Never paste
a key into any chat.

**Can Blanc hack for me?**
Blanc does authorized security research: your own systems, public bug bounty
programs, and targets you have permission to test. It will not do
unauthorized hacking, malware, shell uploads, or credential theft — in any
mode, including Full Permission.

**Can Blanc trade real money?**
No. Paper trading only, by design. Broker logins are blocked.

**Does Blanc work offline?**
The UI, memory, files, and scheduler are local, but chat needs a model API,
so it needs internet unless you point a custom endpoint at a local model
server.

**How is Blanc different from a chatbot?**
A chatbot answers. Blanc plans, uses tools, spawns a team, checks its own
work, remembers, schedules, and reports verified results.

**Who made Blanc?**
Lavish Gangwar, a cybersecurity researcher from India who wanted his own
agent — any model, his rules, his machine — and built it in the open.

## Roadmap

- Deeper connector OAuth flows with one-tap connect
- More specialist skills and playbooks
- Faster long-run parallel execution with resumable missions
- Mobile-friendly installable web app
- Community connectors and skills

Roadmap items are plans, not promises. What is in this README above the
roadmap is what exists today.

## Contributing

Issues and pull requests are welcome.

1. Fork, branch, make your change.
2. Add or update tests (`test_*.py`) — untested features do not merge.
3. Keep secrets out of code, tests, and commits. Use fake placeholders.
4. Keep safety lines hard: authorized-only security, paper-only trading,
   approval gate on by default.
5. Describe what you tested, exactly. No fake "done".

## License

MIT — use it, fork it, make it yours. See [`LICENSE`](LICENSE).

---

<p align="center"><img src="assets/blanc-character.svg" alt="Blanc" width="140"/></p>
<p align="center"><b>Blanc</b> — your own personal AI agent. Any model. Your machine. Your rules.</p>
<p align="center">Built by <a href="https://github.com/MrVempiree">Lavish Gangwar</a> · Cybersecurity Researcher</p>

## Self-Healing

Blanc checks its own health when you save your key/settings and once a
day: model/settings, tools, connectors, memory/scheduler and stuck runs.
Safe fixes happen automatically (stale cleanup, retry, routing/setting
repair) with a before/after audit log in `workspace/selfheal/`.

Code self-patch is guarded: backup first, patch applied to a copy,
tests run, applied only if tests pass, automatic rollback on failure.
Safety lines, secret handling and approval rules can never be changed
by self-patch — such patches are rejected. Daily self-research writes
an improvement note from activity/failure data with add/remove/upgrade
suggestions. Toggle with `BLANC_SELFHEAL=0` (default on).

Blanc greets every user normally; your name is used only when it is in
your memory or custom instructions — nothing is hardcoded.
