"""Blanc connector catalog.

Every connector in one place, with its fields, setup steps, and
live-test details. Secrets are always shown masked and never appear
in full in logs or results. Python standard library only.
"""

import base64
import copy
import json
import os
import re
import string
import urllib.error
import urllib.parse
import urllib.request

__all__ = [
    "CATALOG",
    "mask_secret",
    "read_env_file",
    "write_env_values",
    "get_catalog",
    "save_connector_fields",
    "disconnect_connector",
    "set_connector_enabled",
    "test_connector",
    "add_custom_connector",
    "list_custom_connectors",
    "remove_custom_connector",
    "call_custom_connector",
    "connector_status_summary",
]


# ---------------------------------------------------------------------------
# Small helpers for building the catalog (keeps the data below readable)
# ---------------------------------------------------------------------------

def _f(key, label, env_key, secret=False, placeholder="", required=True):
    return {
        "key": key,
        "label": label,
        "env_key": env_key,
        "secret": bool(secret),
        "placeholder": placeholder,
        "required": bool(required),
    }


def _t(url, auth_header=None, auth_type=None, method="GET",
       ok_statuses=(200,), headers=None, body=None,
       username_key=None, password_key=None):
    spec = {"method": method, "url": url, "ok_statuses": list(ok_statuses)}
    if auth_header:
        spec["auth_header"] = auth_header
    if auth_type:
        spec["auth_type"] = auth_type
    if headers:
        spec["headers"] = dict(headers)
    if body is not None:
        spec["body"] = body
    if username_key:
        spec["username_key"] = username_key
    if password_key:
        spec["password_key"] = password_key
    return spec


def _c(cid, name, category, auth, description, fields, setup, tools, test):
    return {
        "id": cid,
        "name": name,
        "category": category,
        "auth": auth,
        "description": description,
        "fields": fields,
        "setup": setup,
        "tools": tools,
        "test": test,
    }


_MAIL = "Mail, Calendar, Files"
_DEV = "Dev"
_CHAT = "Chat, Social"
_PROD = "Productivity"
_BOUNTY = "Bug Bounty"
_GENERIC = "Generic"

_GOOGLE_FIELDS = [
    _f("client_id", "Google Client ID", "GOOGLE_CLIENT_ID",
       placeholder="xxxx.apps.googleusercontent.com"),
    _f("client_secret", "Google Client Secret", "GOOGLE_CLIENT_SECRET",
       secret=True, placeholder="GOCSPX-..."),
    _f("oauth_token", "Google OAuth Access Token", "GOOGLE_OAUTH_TOKEN",
       secret=True, placeholder="ya29...."),
]
_GOOGLE_SETUP = (
    "Create a project in Google Cloud Console, enable the API, create "
    "a Desktop app OAuth client, then get a token with the helper in "
    "CONNECTORS.md. Note: access tokens expire within a few hours and "
    "refreshing needs the client id/secret; a public app for other "
    "people may require Google's OAuth verification/review."
)
_GOOGLE_TEST = _t(
    "https://www.googleapis.com/drive/v3/about?fields=user",
    auth_header="Authorization: Bearer {oauth_token}",
)

CATALOG = [
    # ---------------- Mail, Calendar, Files ----------------
    _c(
        "gmail", "Gmail", _MAIL, "app_password",
        "Read and search Gmail, and send mail after approval.",
        [
            _f("address", "Gmail Address", "GMAIL_ADDRESS",
               placeholder="you@gmail.com"),
            _f("app_password", "Gmail App Password", "GMAIL_APP_PASSWORD",
               secret=True, placeholder="16-character app password"),
        ],
        "Turn on Google Account > Security > 2-Step Verification, then "
        "create a password for Blanc under App passwords. Your normal "
        "Gmail password will not work. On a Workspace account, an admin "
        "can disable app passwords.",
        ["gmail_search", "gmail_read", "gmail_send", "gmail_draft"],
        None,
    ),
    _c(
        "outlook_imap", "Outlook (IMAP)", _MAIL, "app_password",
        "Read and search Outlook/Hotmail mail over IMAP.",
        [
            _f("address", "Outlook Address", "OUTLOOK_ADDRESS",
               placeholder="you@outlook.com"),
            _f("app_password", "Outlook App Password",
               "OUTLOOK_APP_PASSWORD", secret=True,
               placeholder="app password"),
        ],
        "Turn on two-step verification for your Microsoft account and "
        "create an app password (account.microsoft.com > Security). "
        "Note: basic IMAP login has been disabled on some Microsoft "
        "accounts; there this will not work and OAuth is required.",
        ["outlook_search", "outlook_read"],
        None,
    ),
    _c(
        "google_calendar", "Google Calendar", _MAIL, "oauth",
        "View calendar events and create events after approval.",
        [
            _f("ics_url", "Calendar Secret iCal URL",
               "GOOGLE_CALENDAR_ICS_URL", secret=True,
               placeholder="https://calendar.google.com/calendar/ical/...",
               required=False),
        ] + [dict(f, required=False)
             for f in copy.deepcopy(_GOOGLE_FIELDS)],
        "To only view events, the secret iCal URL from Calendar "
        "Settings > Integrate calendar is enough (that URL acts like a "
        "password, do not share it). To create events: " + _GOOGLE_SETUP,
        ["calendar_list_events", "calendar_create_event"],
        _GOOGLE_TEST,
    ),
    _c(
        "google_drive", "Google Drive", _MAIL, "oauth",
        "Search and read Drive files, and upload after approval.",
        copy.deepcopy(_GOOGLE_FIELDS),
        _GOOGLE_SETUP,
        ["drive_search", "drive_read", "drive_upload"],
        _GOOGLE_TEST,
    ),
    _c(
        "google_docs", "Google Docs", _MAIL, "oauth",
        "Read Google Docs, and create/edit them after approval.",
        copy.deepcopy(_GOOGLE_FIELDS),
        _GOOGLE_SETUP,
        ["docs_read", "docs_create", "docs_append"],
        _GOOGLE_TEST,
    ),
    _c(
        "google_sheets", "Google Sheets", _MAIL, "oauth",
        "Read Sheets and write rows after approval.",
        [dict(f, required=False) for f in copy.deepcopy(_GOOGLE_FIELDS)] + [
            _f("api_key", "Google Sheets API Key (public sheet read only)",
               "GOOGLE_SHEETS_API_KEY", secret=True, placeholder="AIza...",
               required=False),
        ],
        _GOOGLE_SETUP,
        ["sheets_read", "sheets_append"],
        _GOOGLE_TEST,
    ),
    _c(
        "dropbox", "Dropbox", _MAIL, "token",
        "List and download Dropbox files, and upload after approval.",
        [
            _f("access_token", "Dropbox Access Token",
               "DROPBOX_ACCESS_TOKEN", secret=True, placeholder="sl...."),
        ],
        "Create an app at dropbox.com/developers/apps, choose "
        "permissions, then click Generate access token. Note: a "
        "generated token can expire within a few hours; longer access "
        "needs the OAuth refresh flow.",
        ["dropbox_list", "dropbox_upload_text"],
        _t("https://api.dropboxapi.com/2/users/get_current_account",
           auth_header="Authorization: Bearer {access_token}",
           method="POST", headers={"Content-Type": "application/json"},
           body="null"),
    ),
    # ---------------- Dev ----------------
    _c(
        "github", "GitHub", _DEV, "token",
        "View repos, issues, and PRs; write actions need approval.",
        [
            _f("token", "GitHub Token", "GITHUB_TOKEN", secret=True,
               placeholder="ghp_... or github_pat_..."),
            _f("username", "GitHub Username", "GITHUB_USERNAME",
               placeholder="MrVempiree", required=False),
        ],
        "Create a token under GitHub Settings > Developer settings > "
        "Personal access tokens, granting only the permissions needed. "
        "Give the token an expiry date.",
        ["github_repos", "github_issues", "github_create_issue",
         "github_pull_requests"],
        _t("https://api.github.com/user",
           auth_header="Authorization: Bearer {token}",
           headers={"Accept": "application/vnd.github+json"}),
    ),
    _c(
        "gitlab", "GitLab", _DEV, "token",
        "View GitLab projects and issues.",
        [
            _f("token", "GitLab Token", "GITLAB_TOKEN", secret=True,
               placeholder="glpat-..."),
        ],
        "Create a token under GitLab Preferences > Access tokens "
        "(read_api or api scope). This is for gitlab.com; for a "
        "self-hosted GitLab, create a Custom connector.",
        ["gitlab_projects", "gitlab_issues"],
        _t("https://gitlab.com/api/v4/user",
           auth_header="Authorization: Bearer {token}"),
    ),
    _c(
        "bitbucket", "Bitbucket", _DEV, "app_password",
        "View Bitbucket repos and pull requests.",
        [
            _f("username", "Bitbucket Username", "BITBUCKET_USERNAME",
               placeholder="username"),
            _f("app_password", "Bitbucket App Password",
               "BITBUCKET_APP_PASSWORD", secret=True,
               placeholder="app password"),
        ],
        "Create a password with only the required permissions under "
        "Bitbucket Personal settings > App passwords. Do not enter "
        "your normal account password here.",
        ["bitbucket_repos", "bitbucket_pull_requests"],
        _t("https://api.bitbucket.org/2.0/user", auth_type="basic",
           username_key="username", password_key="app_password"),
    ),
    _c(
        "jira", "Jira", _DEV, "api_key",
        "Search Jira issues, and comment/update after approval.",
        [
            _f("base_url", "Jira Site URL", "JIRA_BASE_URL",
               placeholder="https://your-team.atlassian.net"),
            _f("email", "Atlassian Email", "JIRA_EMAIL",
               placeholder="you@email.com"),
            _f("api_token", "Jira API Token", "JIRA_API_TOKEN",
               secret=True, placeholder="API token"),
        ],
        "Create a token at id.atlassian.com > Security > API tokens. "
        "This is for Atlassian Cloud; a company Jira may require admin "
        "permission.",
        ["jira_search", "jira_issue", "jira_comment"],
        _t("{base_url}/rest/api/3/myself", auth_type="basic",
           username_key="email", password_key="api_token",
           headers={"Accept": "application/json"}),
    ),
    _c(
        "linear", "Linear", _DEV, "api_key",
        "View Linear issues, and create/update them after approval.",
        [
            _f("api_key", "Linear API Key", "LINEAR_API_KEY", secret=True,
               placeholder="lin_api_..."),
        ],
        "Create a Personal API key under Linear Settings > API. The "
        "key has as much power as your account, so keep it safe.",
        ["linear_issues", "linear_create_issue"],
        _t("https://api.linear.app/graphql",
           auth_header="Authorization: {api_key}", method="POST",
           headers={"Content-Type": "application/json"},
           body='{"query": "{ viewer { id name } }"}'),
    ),
    _c(
        "supabase", "Supabase", _DEV, "api_key",
        "Read data from your Supabase project; writing needs approval.",
        [
            _f("url", "Supabase Project URL", "SUPABASE_URL",
               placeholder="https://xxxx.supabase.co"),
            _f("anon_key", "Supabase Anon Key", "SUPABASE_ANON_KEY",
               secret=True, placeholder="eyJ..."),
        ],
        "Get the URL and anon key from Supabase dashboard > Project "
        "Settings > API. Do not enter the service-role key here, it "
        "bypasses RLS; keep Row Level Security on with the anon key.",
        ["supabase_query", "supabase_insert"],
        _t("{url}/auth/v1/health",
           auth_header="apikey: {anon_key}"),
    ),
    # ---------------- Chat, Social ----------------
    _c(
        "telegram", "Telegram", _CHAT, "token",
        "Run Blanc on your phone through a Telegram bot and send messages.",
        [
            _f("bot_token", "Telegram Bot Token", "TELEGRAM_BOT_TOKEN",
               secret=True, placeholder="123456:ABC-..."),
            _f("allowed_user_id", "Your Telegram User ID",
               "TELEGRAM_ALLOWED_USER_ID", placeholder="123456789",
               required=False),
        ],
        "Send /newbot to @BotFather on Telegram to get a token. Put "
        "your numeric user id on the allowlist so only you can run "
        "the bot. For a 24/7 bot, keep a laptop on or use a VPS.",
        ["telegram_send", "telegram_bot"],
        _t("https://api.telegram.org/bot{bot_token}/getMe",
           auth_type="none"),
    ),
    _c(
        "whatsapp", "WhatsApp", _CHAT, "token",
        "Send and receive messages via the official WhatsApp Business Cloud API.",
        [
            _f("token", "WhatsApp Access Token", "WHATSAPP_TOKEN",
               secret=True, placeholder="EAA..."),
            _f("phone_number_id", "Phone Number ID",
               "WHATSAPP_PHONE_NUMBER_ID", placeholder="1234567890"),
            _f("verify_token", "Webhook Verify Token",
               "WHATSAPP_VERIFY_TOKEN", secret=True,
               placeholder="a word you choose", required=False),
            _f("app_secret", "Meta App Secret", "WHATSAPP_APP_SECRET",
               secret=True, placeholder="app secret", required=False),
            _f("allowed_numbers", "Allowed Numbers",
               "WHATSAPP_ALLOWED_NUMBERS",
               placeholder="91XXXXXXXXXX", required=False),
        ],
        "Create an app in Meta for Developers, add the WhatsApp "
        "product, and get the phone number id and token. Note: "
        "unofficial automation on a personal number breaks WhatsApp "
        "rules and is not offered here; sending messages can incur "
        "Meta charges and need template approval, and a permanent "
        "token requires creating a System User.",
        ["whatsapp_send", "whatsapp_bot"],
        _t("https://graph.facebook.com/v21.0/{phone_number_id}",
           auth_header="Authorization: Bearer {token}"),
    ),
    _c(
        "discord", "Discord", _CHAT, "token",
        "Send and read channel messages through a Discord bot.",
        [
            _f("bot_token", "Discord Bot Token", "DISCORD_BOT_TOKEN",
               secret=True, placeholder="bot token", required=False),
            _f("webhook_url", "Discord Webhook URL", "DISCORD_WEBHOOK_URL",
               secret=True, placeholder="https://discord.com/api/webhooks/...",
               required=False),
        ],
        "Create an application at discord.com/developers, get the "
        "token from the Bot tab, and invite the bot to your server. "
        "Reading messages may require enabling the Message Content "
        "intent.",
        ["discord_send_webhook", "discord_channel_messages"],
        _t("https://discord.com/api/v10/users/@me",
           auth_header="Authorization: Bot {bot_token}"),
    ),
    _c(
        "slack", "Slack", _CHAT, "token",
        "Send messages in a Slack workspace and view channels.",
        [
            _f("bot_token", "Slack Bot Token", "SLACK_BOT_TOKEN",
               secret=True, placeholder="xoxb-...", required=False),
            _f("webhook_url", "Slack Webhook URL", "SLACK_WEBHOOK_URL",
               secret=True, placeholder="https://hooks.slack.com/services/...",
               required=False),
        ],
        "Create an app at api.slack.com/apps, grant Bot Token "
        "Scopes, install it in the workspace, and get the xoxb token. "
        "Workspace admin approval may be required.",
        ["slack_send_webhook", "slack_channels"],
        _t("https://slack.com/api/auth.test",
           auth_header="Authorization: Bearer {bot_token}"),
    ),
    _c(
        "x", "X (Twitter)", _CHAT, "oauth",
        "Post on X and view your account; posting needs approval.",
        [
            _f("api_key", "X API Key", "X_API_KEY", secret=True,
               placeholder="API key"),
            _f("api_secret", "X API Secret", "X_API_SECRET", secret=True,
               placeholder="API secret"),
            _f("access_token", "X Access Token", "X_ACCESS_TOKEN",
               secret=True, placeholder="access token"),
            _f("access_secret", "X Access Token Secret",
               "X_ACCESS_SECRET", secret=True,
               placeholder="access token secret"),
        ],
        "Create an app at developer.x.com and generate the 4 keys "
        "with Read and Write permission. Note: the X API free plan is "
        "very limited; heavier use needs a paid plan.",
        ["x_post", "x_me"],
        None,
    ),
    _c(
        "reddit", "Reddit", _CHAT, "oauth",
        "Search Reddit posts, and post from your account after approval.",
        [
            _f("client_id", "Reddit Client ID", "REDDIT_CLIENT_ID",
               secret=True, placeholder="client id"),
            _f("client_secret", "Reddit Client Secret",
               "REDDIT_CLIENT_SECRET", secret=True,
               placeholder="client secret"),
            _f("username", "Reddit Username", "REDDIT_USERNAME",
               placeholder="username"),
            _f("password", "Reddit Password", "REDDIT_PASSWORD",
               secret=True, placeholder="password"),
        ],
        "Create a script-type app at reddit.com/prefs/apps to get a "
        "client id/secret. Note: follow the Reddit API rules and rate "
        "limits; spam can get the account banned.",
        ["reddit_search", "reddit_post"],
        None,
    ),
    _c(
        "youtube", "YouTube", _CHAT, "api_key",
        "Search YouTube videos and channels.",
        [
            _f("api_key", "YouTube API Key", "YOUTUBE_API_KEY",
               secret=True, placeholder="AIza..."),
        ],
        "Enable the YouTube Data API in Google Cloud Console and "
        "create an API key. There is a daily free quota; once used "
        "up, it resets the next day.",
        ["youtube_search", "youtube_video"],
        _t("https://www.googleapis.com/youtube/v3/videos"
           "?part=id&chart=mostPopular&maxResults=1&key={api_key}",
           auth_type="none"),
    ),
    _c(
        "spotify", "Spotify", _CHAT, "oauth",
        "Search songs on Spotify and view your playlists.",
        [
            _f("client_id", "Spotify Client ID", "SPOTIFY_CLIENT_ID",
               placeholder="client id"),
            _f("client_secret", "Spotify Client Secret",
               "SPOTIFY_CLIENT_SECRET", secret=True,
               placeholder="client secret"),
        ],
        "Create an app in the developer.spotify.com dashboard and get "
        "the client id/secret. Your playlists/playback also need a "
        "user OAuth login; playback control requires Premium.",
        ["spotify_search", "spotify_playlists"],
        None,
    ),
    # ---------------- Productivity ----------------
    _c(
        "notion", "Notion", _PROD, "token",
        "Search and read Notion pages, and create pages after approval.",
        [
            _f("token", "Notion Integration Token", "NOTION_TOKEN",
               secret=True, placeholder="ntn_... ya secret_..."),
        ],
        "Create an internal integration at notion.so/my-integrations, "
        "get the token, then share the pages you want to work with "
        "with the integration, otherwise they will not be visible.",
        ["notion_search", "notion_read", "notion_create_page"],
        _t("https://api.notion.com/v1/users/me",
           auth_header="Authorization: Bearer {token}",
           headers={"Notion-Version": "2022-06-28"}),
    ),
    _c(
        "trello", "Trello", _PROD, "api_key",
        "View Trello boards/cards, and create cards after approval.",
        [
            _f("api_key", "Trello API Key", "TRELLO_API_KEY",
               secret=True, placeholder="API key"),
            _f("token", "Trello Token", "TRELLO_TOKEN", secret=True,
               placeholder="token"),
        ],
        "Create a Power-Up at trello.com/power-ups/admin to get an "
        "API key, then generate a token. The token gets as much power "
        "as your account, so create it with an expiry.",
        ["trello_boards", "trello_cards", "trello_create_card"],
        _t("https://api.trello.com/1/members/me"
           "?key={api_key}&token={token}", auth_type="none"),
    ),
    _c(
        "todoist", "Todoist", _PROD, "token",
        "View Todoist tasks and add tasks after approval.",
        [
            _f("token", "Todoist API Token", "TODOIST_API_TOKEN",
               secret=True, placeholder="API token"),
        ],
        "The API token is under Todoist Settings > Integrations > "
        "Developer.",
        ["todoist_tasks", "todoist_add_task"],
        _t("https://api.todoist.com/rest/v2/projects",
           auth_header="Authorization: Bearer {token}"),
    ),
    _c(
        "airtable", "Airtable", _PROD, "token",
        "Read Airtable bases/records; writing needs approval.",
        [
            _f("token", "Airtable Personal Access Token",
               "AIRTABLE_TOKEN", secret=True, placeholder="pat..."),
        ],
        "Create a personal access token at airtable.com/create/tokens, "
        "granting only the bases and scopes needed. API limits apply "
        "on the free plan.",
        ["airtable_bases", "airtable_records", "airtable_create_record"],
        _t("https://api.airtable.com/v0/meta/whoami",
           auth_header="Authorization: Bearer {token}"),
    ),
    # ---------------- Bug Bounty ----------------
    _c(
        "hackerone", "HackerOne", _BOUNTY, "api_key",
        "View HackerOne reports and programs; submitting needs approval.",
        [
            _f("username", "HackerOne Username", "HACKERONE_USERNAME",
               placeholder="username"),
            _f("api_token", "HackerOne API Token", "HACKERONE_API_TOKEN",
               secret=True, placeholder="API token"),
        ],
        "Create a token under HackerOne Settings > API Token. Note: "
        "API access depends on your account/program; not every "
        "researcher gets everything through the API.",
        ["hackerone_reports", "hackerone_programs"],
        _t("https://api.hackerone.com/v1/hackers/me", auth_type="basic",
           username_key="username", password_key="api_token",
           headers={"Accept": "application/json"}),
    ),
    _c(
        "bugcrowd", "Bugcrowd", _BOUNTY, "token",
        "Track Bugcrowd submissions, with help for guided submitting.",
        [
            _f("api_token", "Bugcrowd API Token", "BUGCROWD_API_TOKEN",
               secret=True, placeholder="API token", required=False),
        ],
        "Bugcrowd API access depends on your plan and program; if "
        "you get a token, enter it here, and even without one the "
        "tracker and guided submit link work. No fake API is promised.",
        ["bugcrowd_tracker", "bugcrowd_guided_submit"],
        None,
    ),
    _c(
        "patchstack", "Patchstack", _BOUNTY, "none",
        "Guided submitting on Patchstack and a tracker for your reports.",
        [],
        "No key needed. Note: Patchstack has no public submit API "
        "for researchers, so Blanc opens a guided link and keeps a "
        "tracker of your reports; it does not submit itself. You "
        "submit on the site yourself.",
        ["patchstack_guided_submit", "patchstack_tracker"],
        None,
    ),
    _c(
        "wordfence", "Wordfence", _BOUNTY, "none",
        "Guided submitting on Wordfence and a tracker for your reports.",
        [],
        "No key needed. Note: Wordfence has no public submit API, "
        "so Blanc opens a guided link and keeps a tracker; it does "
        "not submit itself. You submit on the site yourself.",
        ["wordfence_guided_submit", "wordfence_tracker"],
        None,
    ),
    # ---------------- Generic ----------------
    _c(
        "webhook", "Webhook", _GENERIC, "webhook",
        "Send data to any webhook URL after approval.",
        [
            _f("url", "Webhook URL", "WEBHOOK_URL", secret=True,
               placeholder="https://..."),
            _f("secret", "Webhook Secret (if any)", "WEBHOOK_SECRET",
               secret=True, placeholder="secret", required=False),
        ],
        "Get the webhook URL from the service you want to send data "
        "to (such as a Discord/Slack channel webhook or your own "
        "server). The URL often contains a secret, so treat it like "
        "a key. Sending always happens after approval.",
        ["webhook_send"],
        None,
    ),
    _c(
        "rss", "RSS Feeds", _GENERIC, "none",
        "Read the latest items from any RSS/Atom feed.",
        [],
        "No key needed. Just provide the feed URL and Blanc will "
        "read it to you.",
        ["rss_read"],
        None,
    ),
    _c(
        "weather", "Weather", _GENERIC, "none",
        "Check the weather for any city.",
        [],
        "No key needed. Free public weather data is used, which can "
        "occasionally be a little out of date.",
        ["weather_now", "weather_forecast"],
        None,
    ),
    _c(
        "crypto_price", "Crypto Price", _GENERIC, "none",
        "View live crypto coin prices (information only, no trading).",
        [],
        "No key needed. This is only for viewing prices; it does "
        "not invest real money or trade.",
        ["crypto_price"],
        None,
    ),
]

_BY_ID = {entry["id"]: entry for entry in CATALOG}
_FALSE_VALUES = {"0", "false", "no", "off", "band"}


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def mask_secret(value):
    """Show a secret as ****last4. Empty stays empty."""
    if value is None:
        return ""
    value = str(value)
    if not value:
        return ""
    if len(value) <= 4:
        return "****"
    return "****" + value[-4:]


def _enabled(env, connector_id):
    raw = env.get("CONN_%s_ENABLED" % connector_id.upper())
    if raw is None or str(raw).strip() == "":
        return True
    return str(raw).strip().lower() not in _FALSE_VALUES


def _required_fields(entry):
    return [f for f in entry["fields"] if f.get("required", True)]


def _field_value(env, field):
    return str(env.get(field["env_key"], "") or "").strip()


def _status_for(entry, env):
    if entry["auth"] == "none":
        return "ready"
    required = _required_fields(entry)
    if required and all(_field_value(env, f) for f in required):
        return "configured"
    if not required:
        if any(_field_value(env, f) for f in entry["fields"]):
            return "configured"
        return "not_configured"
    return "not_configured"


def _scrub(text, secrets):
    """Mask the secret wherever it appears in the text."""
    if not text:
        return text
    out = str(text)
    for secret in secrets:
        if secret and len(str(secret)) >= 4:
            out = out.replace(str(secret), mask_secret(secret))
    return out


# ---------------------------------------------------------------------------
# Reading / writing the .env file
# ---------------------------------------------------------------------------

_ENV_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _unquote(value):
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        inner = value[1:-1]
        if value[0] == '"':
            inner = inner.replace('\\"', '"').replace("\\\\", "\\")
        return inner
    return value


def read_env_file(path):
    """Read the '.env' file into a dict. Empty dict if the file is missing."""
    result = {}
    try:
        with open(path, "r", encoding="utf-8") as fh:
            lines = fh.readlines()
    except (OSError, IOError):
        return result
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("export "):
            stripped = stripped[len("export "):].lstrip()
        if "=" not in stripped:
            continue
        key, _, value = stripped.partition("=")
        key = key.strip()
        if _ENV_KEY_RE.match(key):
            result[key] = _unquote(value)
    return result


def _quote(value):
    if value == "":
        return ""
    if any(ch in value for ch in ' \t#"\''):
        return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return value


def write_env_values(path, values):
    """Write values to '.env', keeping other lines/comments as-is.

    A key with an empty value is removed from the file. A new key is
    appended at the end of the file.
    """
    updates = {}
    for key, value in (values or {}).items():
        if not _ENV_KEY_RE.match(str(key)):
            raise ValueError("Invalid env key name: %s" % key)
        updates[str(key)] = "" if value is None else str(value)

    try:
        with open(path, "r", encoding="utf-8") as fh:
            lines = fh.readlines()
    except (OSError, IOError):
        lines = []

    seen = set()
    out_lines = []
    for line in lines:
        stripped = line.strip()
        key = None
        if stripped and not stripped.startswith("#") and "=" in stripped:
            candidate = stripped
            if candidate.startswith("export "):
                candidate = candidate[len("export "):].lstrip()
            candidate = candidate.partition("=")[0].strip()
            if _ENV_KEY_RE.match(candidate):
                key = candidate
        if key is not None and key in updates:
            if key in seen:
                continue  # drop the duplicate line
            seen.add(key)
            if updates[key] == "":
                continue  # empty value = remove the key
            out_lines.append("%s=%s\n" % (key, _quote(updates[key])))
        else:
            out_lines.append(line if line.endswith("\n") else line + "\n")

    for key, value in updates.items():
        if key not in seen and value != "":
            out_lines.append("%s=%s\n" % (key, _quote(value)))

    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    tmp_path = str(path) + ".tmp"
    with open(tmp_path, "w", encoding="utf-8", newline="\n") as fh:
        fh.writelines(out_lines)
    os.replace(tmp_path, path)


# ---------------------------------------------------------------------------
# Viewing / saving / disconnecting / enabling the catalog
# ---------------------------------------------------------------------------

def get_catalog(env=None, custom_store_path=None):
    """A copy of the catalog with each entry's status. Secrets stay masked."""
    if env is None:
        env = dict(os.environ)
    entries = []
    for entry in CATALOG:
        item = copy.deepcopy(entry)
        item["status"] = _status_for(entry, env)
        item["enabled"] = _enabled(env, entry["id"])
        for field in item["fields"]:
            raw = _field_value(env, field)
            field["configured"] = bool(raw)
            field["value"] = mask_secret(raw) if field["secret"] else raw
        entries.append(item)

    if custom_store_path:
        try:
            customs = list_custom_connectors(custom_store_path)
        except (ValueError, OSError):
            customs = []
        for custom in customs:
            entries.append({
                "id": custom["id"],
                "name": custom["name"],
                "category": "Custom",
                "auth": "custom",
                "description": custom.get("description")
                               or "A custom connector you created.",
                "fields": [{
                    "key": "secret",
                    "label": "Secret / API Key",
                    "env_key": "",
                    "secret": True,
                    "placeholder": "",
                    "required": custom.get("auth_type") != "none",
                    "configured": bool(custom.get("secret")),
                    "value": custom.get("secret", ""),
                }],
                "setup": "This is your custom connector. Base URL: %s"
                         % custom.get("base_url", ""),
                "tools": [ep["name"] for ep in custom.get("endpoints", [])],
                "test": None,
                "status": "configured",
                "enabled": _enabled(env, custom["id"]),
                "base_url": custom.get("base_url", ""),
                "auth_type": custom.get("auth_type", "none"),
                "endpoints": copy.deepcopy(custom.get("endpoints", [])),
            })
    return entries


def save_connector_fields(env_path, connector_id, fields):
    """Save a connector's fields to '.env'.

    A masked value (starting with ****) is ignored, so saving again
    from the UI does not overwrite the real secret. An empty value
    removes the key.
    """
    entry = _BY_ID.get(connector_id)
    if entry is None:
        raise ValueError("Connector not found: %s" % connector_id)
    by_key = {}
    for field in entry["fields"]:
        by_key[field["key"]] = field
        by_key[field["env_key"]] = field

    updates = {}
    saved = []
    for key, value in (fields or {}).items():
        field = by_key.get(key)
        if field is None:
            raise ValueError(
                "This connector has no such field: %s" % key)
        value = "" if value is None else str(value).strip()
        if value.startswith("****"):
            continue  # masked, do not touch the real secret
        updates[field["env_key"]] = value
        saved.append(field["key"])

    if updates:
        write_env_values(env_path, updates)

    env = read_env_file(env_path)
    return {
        "id": connector_id,
        "status": _status_for(entry, env),
        "enabled": _enabled(env, connector_id),
        "saved": saved,
    }


def disconnect_connector(env_path, connector_id):
    """Remove all of a connector's keys and its enabled flag from '.env'."""
    entry = _BY_ID.get(connector_id)
    if entry is None:
        return False
    updates = {field["env_key"]: "" for field in entry["fields"]}
    updates["CONN_%s_ENABLED" % connector_id.upper()] = ""
    write_env_values(env_path, updates)
    return True


def set_connector_enabled(env_path, connector_id, enabled):
    """Turn a connector on/off. Off means its tools will not be used."""
    if connector_id not in _BY_ID:
        return False
    write_env_values(env_path, {
        "CONN_%s_ENABLED" % connector_id.upper():
            "true" if enabled else "false",
    })
    return True


# ---------------------------------------------------------------------------
# Live test
# ---------------------------------------------------------------------------

def _default_transport(method, url, headers, body_bytes):
    request = urllib.request.Request(
        url, data=body_bytes, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            text = response.read(65536).decode("utf-8", "replace")
            return response.status, text
    except urllib.error.HTTPError as exc:
        try:
            text = exc.read(65536).decode("utf-8", "replace")
        except Exception:
            text = ""
        return exc.code, text


def _substitute(template, values, quote=False):
    """Replace '{field}' placeholders with values."""
    out = []
    for literal, field_name, _spec, _conv in string.Formatter().parse(
            template):
        out.append(literal)
        if field_name is None:
            continue
        value = str(values.get(field_name, ""))
        if field_name.endswith("url"):
            value = value.rstrip("/")
        elif quote:
            value = urllib.parse.quote(value, safe="-._~:")
        out.append(value)
    return "".join(out)


def test_connector(connector_id, env, transport=None):
    """Live-check a connector's key. The secret is never in the result."""
    entry = _BY_ID.get(connector_id)
    if entry is None:
        return {"ok": False, "configured": False,
                "message": "Connector not found: %s" % connector_id}
    if env is None:
        env = dict(os.environ)

    if entry["auth"] == "none":
        return {"ok": True, "configured": True,
                "message": "This connector needs no key; it is ready."}

    values = {f["key"]: _field_value(env, f) for f in entry["fields"]}
    missing = [f["label"] for f in _required_fields(entry)
               if not values.get(f["key"])]
    if missing:
        return {
            "ok": False,
            "configured": False,
            "message": "Fill these in first: %s. Then it can be tested."
                       % ", ".join(missing),
        }

    if entry["fields"] and not any(values.values()):
        return {
            "ok": False,
            "configured": False,
            "message": "Fill these in first: %s. Then it can be tested."
                       % ", ".join(f["label"] for f in entry["fields"]),
        }

    spec = entry.get("test")
    if not spec:
        return {
            "ok": False,
            "configured": True,
            "message": "It is configured; the live test runs through "
                       "this connector's tool.",
        }

    needed = set(re.findall(r"\{([A-Za-z0-9_]+)\}",
                            spec["url"] + " "
                            + spec.get("auth_header", "")))
    if spec.get("auth_type") == "basic":
        needed.add(spec.get("username_key", ""))
        needed.add(spec.get("password_key", ""))
    if any(not values.get(key) for key in needed):
        return {
            "ok": False,
            "configured": True,
            "message": "It is configured; the live test runs through "
                       "this connector's tool.",
        }

    headers = dict(spec.get("headers") or {})
    if spec.get("auth_header"):
        name, _, template = spec["auth_header"].partition(":")
        headers[name.strip()] = _substitute(template.strip(), values)
    elif spec.get("auth_type") == "basic":
        user = values.get(spec.get("username_key", ""), "")
        password = values.get(spec.get("password_key", ""), "")
        token = base64.b64encode(
            ("%s:%s" % (user, password)).encode("utf-8")).decode("ascii")
        headers["Authorization"] = "Basic " + token

    url = _substitute(spec["url"], values, quote=True)
    body = spec.get("body")
    body_bytes = body.encode("utf-8") if isinstance(body, str) else body
    secrets = [values[f["key"]] for f in entry["fields"] if f["secret"]]

    try:
        status, _text = (transport or _default_transport)(
            spec.get("method", "GET"), url, headers, body_bytes)
    except Exception:
        # Error details can contain the URL/secret, so they are not shown.
        return {
            "ok": False,
            "configured": True,
            "message": "A network error occurred. Check your internet "
                       "and setup, then try again.",
        }

    ok = status in spec.get("ok_statuses", [200])
    if ok:
        message = "Live test passed; the key works."
    else:
        message = ("Live test failed (status %s). Check the key and "
                   "permissions." % status)
    return {"ok": ok, "configured": True, "status": status,
            "message": _scrub(message, secrets)}


# ---------------------------------------------------------------------------
# Custom connectors (connect your own API)
# ---------------------------------------------------------------------------

_CUSTOM_METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD",
                   "OPTIONS"}
_WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
_CUSTOM_AUTH_TYPES = {"none", "api_key", "bearer", "basic"}
_HEADER_NAME_RE = re.compile(r"^[A-Za-z0-9-]+$")


def _slug(text):
    slug = re.sub(r"[^a-z0-9]+", "_", str(text).strip().lower())
    return slug.strip("_")


def _load_custom_store(store_path):
    try:
        with open(store_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, IOError):
        return []
    except ValueError:
        raise ValueError("The custom connector file is corrupt and "
                         "could not be read: %s" % store_path)
    if isinstance(data, dict):
        data = data.get("connectors", [])
    if not isinstance(data, list):
        raise ValueError("The custom connector file format is invalid.")
    return [item for item in data if isinstance(item, dict)]


def _save_custom_store(store_path, connectors):
    directory = os.path.dirname(os.path.abspath(store_path))
    os.makedirs(directory, exist_ok=True)
    tmp_path = str(store_path) + ".tmp"
    with open(tmp_path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump({"connectors": connectors}, fh,
                  ensure_ascii=False, indent=2)
        fh.write("\n")
    os.replace(tmp_path, store_path)


def _masked_custom(record):
    item = copy.deepcopy(record)
    masked = mask_secret(item.get("secret", ""))
    item["secret"] = masked
    item["secret_masked"] = masked
    return item


def add_custom_connector(store_path, spec):
    """Save a new custom connector (or update one with the same name).

    The secret lives only in the store file and is returned masked.
    Sending a masked secret again keeps the existing secret.
    """
    spec = spec or {}
    name = str(spec.get("name", "")).strip()
    if not name:
        raise ValueError("A custom connector name is required.")
    slug = _slug(name)
    if not slug:
        raise ValueError("The name must contain at least one letter or number.")

    base_url = str(spec.get("base_url", "")).strip().rstrip("/")
    parsed = urllib.parse.urlparse(base_url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("The base URL must start with http:// or "
                         "https://, e.g. https://api.example.com")

    auth_type = str(spec.get("auth_type", "none")).strip().lower()
    if auth_type not in _CUSTOM_AUTH_TYPES:
        raise ValueError("auth_type must be one of: %s"
                         % ", ".join(sorted(_CUSTOM_AUTH_TYPES)))
    auth_header_name = str(
        spec.get("auth_header_name") or "X-API-Key").strip()
    if not _HEADER_NAME_RE.match(auth_header_name):
        raise ValueError("Invalid auth header name: %s"
                         % auth_header_name)

    endpoints_in = spec.get("endpoints") or []
    if not isinstance(endpoints_in, list) or not endpoints_in:
        raise ValueError("At least one endpoint is required.")
    endpoints = []
    seen_names = set()
    for raw in endpoints_in:
        if not isinstance(raw, dict):
            raise ValueError("Each endpoint must be a dict.")
        ep_name = _slug(raw.get("name", ""))
        if not ep_name:
            raise ValueError("Each endpoint needs a name.")
        if ep_name in seen_names:
            raise ValueError("Duplicate endpoint name: %s" % ep_name)
        seen_names.add(ep_name)
        method = str(raw.get("method", "GET")).strip().upper()
        if method not in _CUSTOM_METHODS:
            raise ValueError("Invalid endpoint method: %s" % method)
        path = str(raw.get("path", "")).strip()
        if not path:
            raise ValueError("Endpoint %s needs a path." % ep_name)
        if not path.startswith("/"):
            path = "/" + path
        endpoints.append({
            "name": ep_name,
            "method": method,
            "path": path,
            "description": str(raw.get("description", "")).strip(),
        })

    custom_id = "custom_" + slug
    connectors = _load_custom_store(store_path)
    existing = next((c for c in connectors if c.get("id") == custom_id),
                    None)

    secret = str(spec.get("secret", "") or "").strip()
    if secret.startswith("****") and existing:
        secret = str(existing.get("secret", "") or "")
    username = str(spec.get("username", "") or "").strip()
    if auth_type != "none" and not secret:
        raise ValueError("A secret/API key is required for this auth type.")
    if auth_type == "basic" and not username:
        raise ValueError("A username is required for basic auth.")

    record = {
        "id": custom_id,
        "name": name,
        "description": str(spec.get("description", "")).strip(),
        "base_url": base_url,
        "auth_type": auth_type,
        "auth_header_name": auth_header_name,
        "secret": secret,
        "username": username,
        "endpoints": endpoints,
    }
    if existing is not None:
        connectors[connectors.index(existing)] = record
    else:
        connectors.append(record)
    _save_custom_store(store_path, connectors)
    return _masked_custom(record)


def list_custom_connectors(store_path):
    """All custom connectors, secrets masked only."""
    return [_masked_custom(record)
            for record in _load_custom_store(store_path)]


def remove_custom_connector(store_path, custom_id):
    connectors = _load_custom_store(store_path)
    kept = [c for c in connectors if c.get("id") != custom_id]
    if len(kept) == len(connectors):
        return False
    _save_custom_store(store_path, kept)
    return True


def call_custom_connector(store_path, custom_id, endpoint_name,
                          params=None, body=None, approve=None,
                          transport=None):
    """Call a custom connector endpoint.

    {param} placeholders in the path are filled from params; leftover
    params become the query string. Write methods
    (POST/PUT/PATCH/DELETE) never run without approval.
    """
    record = next(
        (c for c in _load_custom_store(store_path)
         if c.get("id") == custom_id), None)
    if record is None:
        return {"ok": False, "status": None, "text": "",
                "message": "Custom connector not found: %s" % custom_id}
    endpoint = next(
        (ep for ep in record.get("endpoints", [])
         if ep.get("name") == endpoint_name), None)
    if endpoint is None:
        return {"ok": False, "status": None, "text": "",
                "message": "Endpoint not found: %s" % endpoint_name}

    method = str(endpoint.get("method", "GET")).upper()
    if method in _WRITE_METHODS:
        action = ("Send a %s request to endpoint '%s' of custom "
                  "connector '%s'?" % (method, endpoint_name,
                                       record.get("name", custom_id)))
        approved = False
        if approve is not None:
            try:
                approved = approve(action) is True
            except Exception:
                approved = False
        if not approved:
            return {
                "ok": False,
                "blocked": True,
                "status": None,
                "text": "",
                "message": "Approval was not given, so the %s request "
                           "was not sent." % method,
            }

    params = dict(params or {})
    path = str(endpoint.get("path", "/"))
    used = set()

    def _fill(match):
        key = match.group(1)
        if key in params:
            used.add(key)
            return urllib.parse.quote(str(params[key]), safe="")
        return match.group(0)

    path = re.sub(r"\{([A-Za-z0-9_]+)\}", _fill, path)
    url = str(record.get("base_url", "")).rstrip("/") + path
    leftover = {k: v for k, v in params.items() if k not in used}
    if leftover:
        separator = "&" if "?" in url else "?"
        url += separator + urllib.parse.urlencode(leftover)

    headers = {}
    secret = str(record.get("secret", "") or "")
    auth_type = record.get("auth_type", "none")
    if auth_type == "api_key" and secret:
        headers[record.get("auth_header_name") or "X-API-Key"] = secret
    elif auth_type == "bearer" and secret:
        headers["Authorization"] = "Bearer " + secret
    elif auth_type == "basic" and secret:
        token = base64.b64encode(
            ("%s:%s" % (record.get("username", ""), secret))
            .encode("utf-8")).decode("ascii")
        headers["Authorization"] = "Basic " + token

    body_bytes = None
    if body is not None:
        if isinstance(body, (dict, list)):
            body_bytes = json.dumps(body).encode("utf-8")
            headers.setdefault("Content-Type", "application/json")
        elif isinstance(body, bytes):
            body_bytes = body
        else:
            body_bytes = str(body).encode("utf-8")

    try:
        status, text = (transport or _default_transport)(
            method, url, headers, body_bytes)
    except Exception:
        return {
            "ok": False,
            "status": None,
            "text": "",
            "message": "A network error occurred. Check your internet "
                       "and the base URL, then try again.",
        }

    return {
        "ok": 200 <= int(status) < 300,
        "status": status,
        "text": _scrub(text or "", [secret]),
    }


# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------

def connector_status_summary(env=None, custom_store_path=None):
    """How many are ready/configured/remaining, plus a short list of each."""
    entries = get_catalog(env=env, custom_store_path=custom_store_path)
    counts = {"ready": 0, "configured": 0, "not_configured": 0,
              "total": len(entries)}
    connectors = []
    for entry in entries:
        counts[entry["status"]] = counts.get(entry["status"], 0) + 1
        connectors.append({
            "id": entry["id"],
            "name": entry["name"],
            "status": entry["status"],
            "enabled": entry["enabled"],
        })
    return {"counts": counts, "connectors": connectors}
