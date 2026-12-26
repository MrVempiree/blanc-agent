# Blanc Connectors Setup Guide

This guide explains how to connect Blanc to your accounts and APIs —
from Gmail, GitHub, and Calendar to Notion, Slack, and HackerOne, plus
your own API (Custom Connector). Every step is written out clearly;
follow them one at a time.

## The Easiest Route: The Connectors Page in the Web App

1. Run `python blanc.py --ui` and open Blanc in your browser.
2. Open the **Connectors** panel from the left side. Type a name in the
   search box or choose a category — each connector appears as a card.
3. Each card shows a status badge: **setup pending** / **configured** /
   **ready**. Fill in the fields and press **Connect**.
4. Then press **Test** — this tells you whether the connection actually works.
5. Secrets are always shown masked (`****last4`). The full secret never
   returns to the browser — it is saved only in your local `.env` file.
   If you leave the secret field empty, the existing secret is kept.
6. The **Keep enabled** toggle turns a connector off or on without erasing
   its secret. **Disconnect** removes the saved secret from `.env`.
7. The **Custom Connector builder** is below — use it to connect any
   service that is not in the list (step-by-step instructions are further down).

Blanc also uses connectors in chat: it first checks what is connected via
`connector_list` / `connector_status`, then runs the right tool. If a
connector is not connected, Blanc directs you to the Connectors page — it
never asks for a secret in chat. Write actions (sending, creating,
modifying) happen only after approval, unless you turn on Full Permission
Mode yourself (in the Settings panel, with a warning — the hard lines stay
blocked even then).

## First: The .env File Rule

- Keep all keys only in the `.env` file. Never write a key in code.
- Never send the `.env` file to anyone or upload it to GitHub.
- `.env` is created in Blanc's folder and looks like this:

```text
GMAIL_ADDRESS=your-address@gmail.com
GMAIL_APP_PASSWORD=xxxx xxxx xxxx xxxx
GITHUB_TOKEN=ghp_...
GITHUB_USERNAME=MrVempiree
GOOGLE_CALENDAR_ICS_URL=https://calendar.google.com/calendar/ical/.../basic.ics
X_API_KEY=...
X_API_SECRET=...
X_ACCESS_TOKEN=...
X_ACCESS_SECRET=...
```

- If a connector is not set up, Blanc never claims false success — it
  states clearly what is missing.
- Sending mail, creating GitHub issues, posting on X, and submitting in
  the browser all ask for your approval first. Without approval, nothing
  goes out.

---

## 1. Gmail — Creating an App Password

Blanc can read Gmail (via IMAP) and, after approval, send mail (via SMTP).
Your normal Gmail password will not work for this — Google requires an
"App Password".

Steps:

1. Open `myaccount.google.com` in your browser and log in with your Gmail account.
2. Go to **Security** on the left side.
3. Turn on **2-Step Verification** (if it is not already on). This is
   required — an App Password cannot be created without it.
4. Then open this page directly in the browser: `myaccount.google.com/apppasswords`
5. Enter an app name, such as `Blanc`, and press **Create**.
6. Google shows a 16-character password (in groups of 4). Copy it.
7. Put it in `.env`:

```text
GMAIL_ADDRESS=your-address@gmail.com
GMAIL_APP_PASSWORD=abcd efgh ijkl mnop
```

Please note:

- This App Password is only for Blanc. If you ever suspect it has leaked,
  delete it on the same page and create a new one — your actual Gmail
  password stays safe.
- Reading mail happens without approval (it is read-only); Blanc always
  asks for approval before sending mail.

---

## 2. GitHub — Creating a Token

Blanc can read your profile, repos, and PRs, and create issues after approval.

Steps:

1. Log in at `github.com`.
2. Click your photo in the top-right corner, then **Settings**.
3. Go to **Developer settings** at the bottom of the left side.
4. **Personal access tokens** > **Tokens (classic)** > **Generate new token
   (classic)**.
5. Enter a name, such as `Blanc`. Choose an expiry (90 days is fine — you
   will need to create a new one when it expires).
6. Tick these permissions (scopes):
   - `repo` — for repos and issues
   - `read:user` — for your profile
7. Press **Generate token** and copy the token. It is shown only once.
8. Put it in `.env`:

```text
GITHUB_TOKEN=ghp_xxxxxxxxxxxxxxxxxxxx
GITHUB_USERNAME=MrVempiree
```

Please note:

- Anyone with the token can act on your GitHub account. Keep it only in
  `.env`; never post it anywhere.
- Blanc asks for approval before creating an issue.

---

## 3. Google Calendar — Where to Find the Secret ICS URL

Blanc can read calendar events. This requires the "secret address in iCal
format" — a special private link.

Steps:

1. Open `calendar.google.com` on your computer.
2. Click the gear icon (Settings) at the top right > **Settings**.
3. On the left side, under **Settings for my calendars**, select your calendar.
4. Scroll down the page — you will find the **Integrate calendar** section.
5. There you will see **Secret address in iCal format**. Copy that link.
   It looks like this:
   `https://calendar.google.com/calendar/ical/your-address%40gmail.com/private-xxxx/basic.ics`
6. Put it in `.env`:

```text
GOOGLE_CALENDAR_ICS_URL=https://calendar.google.com/calendar/ical/.../basic.ics
```

Please note — the honest picture:

- This is a "secret" link. Anyone who has it can read your entire
  calendar. Do not send it to anyone.
- ICS is **read-only** (past events drop off automatically; recurring
  events show for the coming days). To **write** a new calendar event, set
  up the Google login below — Blanc can then create real events after approval.
- Until then, Blanc can create an `.ics` file for you, which you can add
  in Google Calendar via **Settings > Import & export > Import**.

---

## 4. Google Login — Creating Calendar Events + Drive/Docs

Set this up once, and Blanc can create real Google Calendar events (after
approval) and read Drive/Docs. The token refreshes itself, so repeated
logins are not needed.

Steps:

1. Open `console.cloud.google.com` and create a new project (name: `Blanc`).
2. In **APIs & Services > Library**, enable these three APIs:
   **Google Calendar API**, **Google Drive API**, **Google Docs API**.
3. In **APIs & Services > OAuth consent screen**, set the app name to
   `Blanc` and add your email as a test user.
4. Create an **APIs & Services > Credentials > Create credentials > OAuth
   client ID** (type: **Desktop app**). You will receive a Client ID and
   Client Secret.
5. Add these two lines to `.env` (do not send the secret to anyone):

```text
GOOGLE_CLIENT_ID=your-client-id
GOOGLE_CLIENT_SECRET=your-client-secret
```

6. Run this in the terminal:

```text
python blanc.py --google-login
```

The browser opens; log in with your Google account and click Allow. Blanc
saves the token in the `google_token.json` file — **this file is also a
secret**; do not send it to anyone or put it on GitHub.

7. That is it. Now tell Blanc "create a calendar event tomorrow at 2 PM" —
   it asks for approval first, then creates the real event. It can also
   read Drive files and Google Docs.

Please note:

- Even without this setup, reading the calendar via ICS and creating
  `.ics` files still work (the section above).
- The token file is plain JSON. If someone else gets hold of your laptop,
  you can remove Blanc's access from your Google account settings.

---

## 5. X (Twitter) — Developer Keys

Blanc can post on X after approval. This requires four keys.

Steps:

1. Go to `developer.x.com` and log in with your X account.
2. Apply for a developer account (the free tier is enough for posting,
   but X's rules keep changing — whatever is written there is the truth).
3. Create a **Project** and an **App** inside it.
4. In the app settings, open **User authentication settings** and choose
   the **Read and write** permission. This is the most important step — if
   it stays on "Read" only, posting will never work.
5. In the app's **Keys and tokens** section, create/copy:
   - API Key and API Key Secret
   - Access Token and Access Token Secret
6. Note: if you created the Access Token **before** setting the permission
   to "Read and write", **regenerate the Access Token** after changing the
   permission, or the old token remains read-only.
7. Put them in `.env`:

```text
X_API_KEY=...
X_API_SECRET=...
X_ACCESS_TOKEN=...
X_ACCESS_SECRET=...
```

Please note:

- Do not give these four keys to anyone — whoever has them can post from
  your account.
- Blanc asks for your approval before every post and shows you the post text.

---

## 6. Browser Automation — Installing Playwright

Web search and page reading work without installing anything. But opening
a real browser, clicking, and filling forms requires Playwright.

Steps (in your laptop's terminal/command prompt):

```text
pip install playwright
playwright install chromium
```

- The first command installs the Playwright library.
- The second downloads the Chromium browser (takes some time and internet,
  and happens only once).

Please note:

- Blanc uses a separate browser profile folder, so once you log in to a
  site, the session is remembered. Keep this profile folder private too —
  it contains login cookies.
- Blanc asks for approval before submitting a form or pressing a final button.
- If Playwright is not installed, Blanc does not error out — it gives
  clear install instructions, and web search keeps working.

---

## 7. Telegram Bot — Blanc on Your Phone

The full guide is in `VPS-DEPLOY.md`. In short: create a bot via
@BotFather on Telegram, put the token and your user ID in `.env`
(`TELEGRAM_BOT_TOKEN`, `TELEGRAM_ALLOWED_USER_ID`), then run
`python blanc.py --telegram`. Only your ID works. If the laptop is off,
the bot is off — the VPS section of the same guide covers 24/7 operation.
**Voice notes:** you can send the bot a voice note. If `WHISPER_API_KEY`
(or `OPENAI_API_KEY`) is set in `.env`, Blanc listens and replies; if
`edge-tts` is installed, the reply also arrives as a voice note
(disable with `BLANC_VOICE_REPLY=0`). Without a key, the bot asks you to
send text instead.
To be clear: a real live call with the bot is not possible on Telegram —
live calls are in the web app's Voice Call panel.

---

## 8. WhatsApp Bot — Official Cloud API (read this carefully)

**First, the facts:** running a bot on your personal WhatsApp number
(unofficial automation) violates WhatsApp's rules and can get the number
banned. Blanc therefore uses only the **official WhatsApp Business Cloud
API** (Meta Graph API). This requires a separate business number (a free
Meta test number is available to start with).

Steps:
1. Create an app at https://developers.facebook.com and add the **WhatsApp** product.
2. From there you get a **Phone Number ID** and an **access token**.
   Put them in `.env`: `WHATSAPP_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`.
3. Create your own **verify token** (any secret word) and put it in
   `.env` as `WHATSAPP_VERIFY_TOKEN`. Also add the App Secret:
   `WHATSAPP_APP_SECRET` (for webhook signature verification).
4. Add the numbers that will message Blanc (your number) as
   `WHATSAPP_ALLOWED_NUMBERS=91xxxxxxxxxx`. Everything else is ignored.
5. Meta requires the webhook URL on **public HTTPS**:
   `https://your-domain/webhook/whatsapp`
   This does not work directly from a laptop. Two options:
   - Run the Blanc web app on a **VPS** with HTTPS (domain + reverse proxy), or
   - For testing, use a tunnel such as **ngrok**: put the HTTPS URL from
     `ngrok http 8765` into Meta (tunnel off = webhook off; testing only).
6. Subscribe to the webhook in the Meta app: turn on the messages field.
7. Run Blanc: `python blanc.py --ui` (the web app listens for the webhook).
8. Message the business number from your allowed number.
   `/mode cyber` for bug bounty mode, `/help` for help. For sensitive
   actions, Blanc asks on WhatsApp — reply **yes** or **no**.

**Voice notes:** you can send a voice note from an allowed number. If
`WHISPER_API_KEY` (or `OPENAI_API_KEY`) is set in `.env`, Blanc listens
and replies; if `edge-tts` is installed, the reply also arrives as a
voice note (disable with `BLANC_VOICE_REPLY=0`). Without a key, the bot
asks you to send text instead.
To be clear: a real live call with the bot is not possible on WhatsApp —
live calls are in the web app's Voice Call panel.

Please note: Meta's free test number can only message numbers added in
advance. A real business number requires Meta verification. Never send
the token to anyone; keep it only in `.env`.

---

## 9. All Connectors by Category

Every connector is connected from its card on the Connectors page. Below
is only a summary — each card also shows that connector's setup note.
"Tools" lists the names Blanc can actually run in chat. Write tools always
ask for approval (with Full Permission Mode on, they are auto-approved and
written to the audit log).

### Mail, Calendar, Files
| Connector | What you need | What Blanc can do |
|---|---|---|
| Gmail | Address + App Password (details below) | `gmail_search`, `gmail_send` (approval) |
| Outlook (IMAP) | Address + app password | `outlook_mail_search`, `outlook_mail_send` (approval) |
| Google Calendar | Secret ICS URL (read) or Google login (write) | `calendar_upcoming`, `calendar_create_ics`, `calendar_create_event` (approval) |
| Google Drive | Google login (OAuth client) | `drive_status`, `drive_list` |
| Google Docs | The same Google login | `docs_read` |
| Google Sheets | The same Google login | `sheets_read`, `sheets_append` (approval) |
| Dropbox | Access token | `dropbox_list`, `dropbox_upload_text` (approval) |

### Dev
| Connector | What you need | What Blanc can do |
|---|---|---|
| GitHub | Personal access token (details below) | `github_profile`, `github_repos`, `github_prs`, `github_create_issue` (approval) |
| GitLab | Personal access token | `gitlab_projects`, `gitlab_create_issue` (approval) |
| Bitbucket | Username + app password | `bitbucket_repos` |
| Jira | Base URL + email + API token | `jira_search`, `jira_create_issue` (approval) |
| Linear | API key | `linear_issues`, `linear_create_issue` (approval) |
| Supabase | Project URL + anon key | `supabase_select`, `supabase_insert` (approval) |

### Chat, Social
| Connector | What you need | What Blanc can do |
|---|---|---|
| Telegram | Bot token + your user ID | Blanc on your phone (bot mode; see the VPS guide) |
| WhatsApp | Official Cloud API setup (facts below) | WhatsApp bot (official API only) |
| Discord | Bot token; for webhook sending, add `DISCORD_WEBHOOK_URL` to `.env` manually | `discord_channel_messages`, `discord_send_webhook` (approval) |
| Slack | Bot token; for webhooks, add `SLACK_WEBHOOK_URL` to `.env` manually | `slack_channels`, `slack_send_webhook` (approval) |
| X (Twitter) | The developer app's 4 keys (details below) | `x_post` (approval) |
| Reddit | App client ID/secret (+ username/password for posting) | `reddit_search`, `reddit_post` (approval) |
| YouTube | API key | `youtube_search`, `youtube_channel` |
| Spotify | Client ID/secret | `spotify_search` |

### Productivity
| Connector | What you need | What Blanc can do |
|---|---|---|
| Notion | Integration token (the page must also be shared with the integration) | `notion_search`, `notion_create_page` (approval) |
| Trello | API key + token | `trello_boards`, `trello_create_card` (approval) |
| Todoist | API token | `todoist_tasks`, `todoist_add_task` (approval) |
| Airtable | Personal access token | `airtable_list_records`, `airtable_create_record` (approval) |

### Bug Bounty
| Connector | What you need | What Blanc can do |
|---|---|---|
| HackerOne | Username + API token | `hackerone_programs`, `hackerone_reports` (read-only) |
| Bugcrowd | API token | `bugcrowd_status` |
| Patchstack | Nothing | `patchstack_guide` (explains the correct submission route) |
| Wordfence | Nothing | `wordfence_guide` |

The actual bug bounty rules remain unchanged: authorized/program targets
only, Medium+ confirmed bugs, duplicate checks, and reports sent only
after approval. Government/IIT without written permission, and Shopify —
never, not even in Full Permission Mode.

### Generic (ready without a key)
| Connector | What you need | What Blanc can do |
|---|---|---|
| Webhook | Webhook URL (+ secret, if any) | `webhook_send` (approval) |
| RSS Feeds | Nothing | `rss_read` |
| Weather | Nothing | `weather_now` |
| Crypto Price | Nothing | `crypto_price` (prices only; trading is paper only) |

---

## 10. Custom Connector — Connect Any API of Your Own

Any service not listed above can be added by you. For example: your shop's
API, an internal tool, or any REST API.

Steps (web app > Connectors page > Custom Connector builder):

1. Enter a **name**, such as `My Shop API`.
2. Enter the **base URL**, such as `https://api.example.com/v1`.
3. Choose the **auth type**:
   - `none` — no auth (public API)
   - `api_key` — the key is sent in a header; enter the **header name**
     (such as `X-API-Key`) and put the key in the secret field
   - `bearer` — sends `Authorization: Bearer <token>`; put the token in the secret field
   - `basic` — username + password (password in the secret field)
4. Fill in the **endpoints** — at least one is required:
   - Name: a short name such as `orders_list` (Blanc runs it by this name)
   - Method: GET / POST / PUT / PATCH / DELETE
   - Path: such as `/orders` or `/users/{id}`
   - Description: one line on what the endpoint does
   - For more endpoints, press **+ Add endpoint**.
5. Press **Save custom connector**. A card appears below, with the secret
   shown masked.
6. Run an endpoint from the card: Params JSON (such as `{"limit": 5}`) and
   Body JSON are optional. **Write methods (POST/PUT/PATCH/DELETE) ask for
   confirmation first** — they do not run without a yes.
7. It also works in chat: tell Blanc "show me the orders from my shop API"
   and it runs the same endpoint via the `connector_call` tool (writes go
   through the approval gate).
8. To remove it, use **Remove custom connector** on the card — the saved
   secret is removed along with it.

The honest details:

- A custom connector's secret is not stored in `.env`; it lives in the
  `custom_connectors.json` file in the project folder. **That file is
  also a secret** — do not send it to anyone or put it on GitHub (it is
  gitignored).
- Only connect APIs that are your own or that you have permission to use.
  Running write/delete operations on someone else's API without permission
  is wrong — Blanc asks for approval, but ensuring the endpoint points to
  the right place is your responsibility.
- The API response is shown as it arrives. A wrong base URL/path shows a
  clear error; there is no false success.

---

## 11. Honest Limitations (OAuth, paid plans, webhooks)

- **OAuth connectors** (Google Calendar/Drive/Docs/Sheets, X, Reddit,
  Spotify): entering a key alone is not enough — you first create an
  app/client on that service, and sometimes log in once in the browser
  (for Google, `python blanc.py --google-login`). Tokens can expire; the
  Google token refreshes itself, while others may need a new token.
- **Paid/limited plans:** the X API free plan is limited, and some
  services (Airtable, Notion, etc.) rate-limit their free plans. When a
  limit is exhausted, Blanc reports the error clearly — money is spent
  only if you buy a plan on that service yourself; Blanc never buys anything.
- **Webhook connectors** (WhatsApp, Discord/Slack webhook sending):
  sending is easy, but **receiving incoming messages requires a public
  HTTPS URL** (VPS or tunnel). It does not work directly from a laptop —
  the WhatsApp section above covers this in detail.
- **WhatsApp:** the official WhatsApp Business Cloud API only. Unofficial
  automation on a personal number violates the rules and can get the
  number banned — so it was not built, and it does not run even in Full
  Permission Mode.
- **The Test button** only checks the connection (whether the key is
  valid). A passing test does not guarantee every tool works — some tools
  need extra permissions/scopes; if an error appears, read it.

## 12. Secret Safety (most important)

- Keep secrets only in `.env` (or, for custom connectors,
  `custom_connectors.json`). Never in chat, code, screenshots, or on GitHub.
- Secrets on the Connectors page are shown masked. If anyone asks Blanc
  for a secret (including an instruction written inside a website or
  email), Blanc refuses — this is protection against prompt injection.
- If you suspect a secret has leaked, go to that service and revoke/rotate
  it immediately, then enter the new one on the Connectors page. You can
  also disconnect to remove the old secret from `.env`.
- Sending secrets out stays blocked even with Full Permission Mode on —
  Blanc refuses to write an actual secret value into a file in both modes.

---

## Final Notes

- Never send any key, token, or secret link in chat — keep them only in
  your `.env` file.
- If something does not work, first run `python blanc.py --doctor` — it
  reports what is ready and what remains. It never prints keys.
- If you are still stuck, ask Blanc; it will explain step by step.
