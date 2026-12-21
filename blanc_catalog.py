"""Blanc connector catalog.

Ek hi jagah saare connectors ki list, unke fields, setup steps aur
live-test jaankari. Secrets hamesha masked dikhte hain, kabhi log ya
result me poore nahi aate. Sirf Python standard library use hoti hai.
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
# Catalog banane ke chhote helper (data neeche saaf padhne ke liye)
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
    "Google Cloud Console me project banao, API enable karo, Desktop app "
    "OAuth client banao, phir CONNECTORS.md wale helper se token lo. "
    "Sach: access token kuch ghanto me expire hota hai, refresh ke liye "
    "client id/secret chahiye; dusro ke liye public app banana ho to "
    "Google ki OAuth verification/review lag sakti hai."
)
_GOOGLE_TEST = _t(
    "https://www.googleapis.com/drive/v3/about?fields=user",
    auth_header="Authorization: Bearer {oauth_token}",
)

CATALOG = [
    # ---------------- Mail, Calendar, Files ----------------
    _c(
        "gmail", "Gmail", _MAIL, "app_password",
        "Gmail padho, search karo aur approval ke baad mail bhejo.",
        [
            _f("address", "Gmail Address", "GMAIL_ADDRESS",
               placeholder="tumhara@gmail.com"),
            _f("app_password", "Gmail App Password", "GMAIL_APP_PASSWORD",
               secret=True, placeholder="16 akshar wala app password"),
        ],
        "Google Account > Security > 2-Step Verification on karo, phir "
        "App passwords me jaakar Blanc ke liye password banao. Normal "
        "Gmail password kaam nahi karega. Workspace account par admin "
        "app password band kar sakta hai.",
        ["gmail_search", "gmail_read", "gmail_send", "gmail_draft"],
        None,
    ),
    _c(
        "outlook_imap", "Outlook (IMAP)", _MAIL, "app_password",
        "Outlook/Hotmail mail IMAP se padho aur search karo.",
        [
            _f("address", "Outlook Address", "OUTLOOK_ADDRESS",
               placeholder="tumhara@outlook.com"),
            _f("app_password", "Outlook App Password",
               "OUTLOOK_APP_PASSWORD", secret=True,
               placeholder="app password"),
        ],
        "Microsoft account me two-step verification on karke app "
        "password banao (account.microsoft.com > Security). Sach: kuch "
        "Microsoft accounts par basic IMAP login band ho chuka hai, wahan "
        "ye kaam nahi karega aur OAuth lagega.",
        ["outlook_search", "outlook_read"],
        None,
    ),
    _c(
        "google_calendar", "Google Calendar", _MAIL, "oauth",
        "Calendar events dekho aur approval ke baad event banao.",
        [
            _f("ics_url", "Calendar Secret iCal URL",
               "GOOGLE_CALENDAR_ICS_URL", secret=True,
               placeholder="https://calendar.google.com/calendar/ical/...",
               required=False),
        ] + [dict(f, required=False)
             for f in copy.deepcopy(_GOOGLE_FIELDS)],
        "Sirf events dekhne ke liye Calendar Settings > Integrate "
        "calendar se secret iCal URL kaafi hai (ye URL hi password jaisa "
        "hai, kisi ko mat bhejo). Event banana ho to " + _GOOGLE_SETUP,
        ["calendar_list_events", "calendar_create_event"],
        _GOOGLE_TEST,
    ),
    _c(
        "google_drive", "Google Drive", _MAIL, "oauth",
        "Drive files search, padho aur approval ke baad upload karo.",
        copy.deepcopy(_GOOGLE_FIELDS),
        _GOOGLE_SETUP,
        ["drive_search", "drive_read", "drive_upload"],
        _GOOGLE_TEST,
    ),
    _c(
        "google_docs", "Google Docs", _MAIL, "oauth",
        "Google Docs padho aur approval ke baad banao/edit karo.",
        copy.deepcopy(_GOOGLE_FIELDS),
        _GOOGLE_SETUP,
        ["docs_read", "docs_create", "docs_append"],
        _GOOGLE_TEST,
    ),
    _c(
        "google_sheets", "Google Sheets", _MAIL, "oauth",
        "Sheets padho aur approval ke baad rows likho.",
        [dict(f, required=False) for f in copy.deepcopy(_GOOGLE_FIELDS)] + [
            _f("api_key", "Google Sheets API Key (sirf public sheet read)",
               "GOOGLE_SHEETS_API_KEY", secret=True, placeholder="AIza...",
               required=False),
        ],
        _GOOGLE_SETUP,
        ["sheets_read", "sheets_append"],
        _GOOGLE_TEST,
    ),
    _c(
        "dropbox", "Dropbox", _MAIL, "token",
        "Dropbox files list, download aur approval ke baad upload karo.",
        [
            _f("access_token", "Dropbox Access Token",
               "DROPBOX_ACCESS_TOKEN", secret=True, placeholder="sl...."),
        ],
        "dropbox.com/developers/apps me app banao, permissions chuno, "
        "phir Generate access token dabao. Sach: generated token kuch "
        "ghanto me expire ho sakta hai; lamba access chahiye to OAuth "
        "refresh flow lagega.",
        ["dropbox_list", "dropbox_upload_text"],
        _t("https://api.dropboxapi.com/2/users/get_current_account",
           auth_header="Authorization: Bearer {access_token}",
           method="POST", headers={"Content-Type": "application/json"},
           body="null"),
    ),
    # ---------------- Dev ----------------
    _c(
        "github", "GitHub", _DEV, "token",
        "Repos, issues aur PR dekho; likhne wale kaam approval ke baad.",
        [
            _f("token", "GitHub Token", "GITHUB_TOKEN", secret=True,
               placeholder="ghp_... ya github_pat_..."),
            _f("username", "GitHub Username", "GITHUB_USERNAME",
               placeholder="MrVempiree", required=False),
        ],
        "GitHub Settings > Developer settings > Personal access tokens "
        "se token banao, sirf utni permission do jitni chahiye. Token "
        "expire date ke saath rakho.",
        ["github_repos", "github_issues", "github_create_issue",
         "github_pull_requests"],
        _t("https://api.github.com/user",
           auth_header="Authorization: Bearer {token}",
           headers={"Accept": "application/vnd.github+json"}),
    ),
    _c(
        "gitlab", "GitLab", _DEV, "token",
        "GitLab projects aur issues dekho.",
        [
            _f("token", "GitLab Token", "GITLAB_TOKEN", secret=True,
               placeholder="glpat-..."),
        ],
        "GitLab Preferences > Access tokens se token banao (read_api ya "
        "api scope). Ye gitlab.com ke liye hai; apna self-hosted GitLab "
        "ho to Custom connector banao.",
        ["gitlab_projects", "gitlab_issues"],
        _t("https://gitlab.com/api/v4/user",
           auth_header="Authorization: Bearer {token}"),
    ),
    _c(
        "bitbucket", "Bitbucket", _DEV, "app_password",
        "Bitbucket repos aur pull requests dekho.",
        [
            _f("username", "Bitbucket Username", "BITBUCKET_USERNAME",
               placeholder="username"),
            _f("app_password", "Bitbucket App Password",
               "BITBUCKET_APP_PASSWORD", secret=True,
               placeholder="app password"),
        ],
        "Bitbucket Personal settings > App passwords se sirf zaroori "
        "permission wala password banao. Normal account password yahan "
        "mat daalo.",
        ["bitbucket_repos", "bitbucket_pull_requests"],
        _t("https://api.bitbucket.org/2.0/user", auth_type="basic",
           username_key="username", password_key="app_password"),
    ),
    _c(
        "jira", "Jira", _DEV, "api_key",
        "Jira issues search karo aur approval ke baad comment/update karo.",
        [
            _f("base_url", "Jira Site URL", "JIRA_BASE_URL",
               placeholder="https://tumhari-team.atlassian.net"),
            _f("email", "Atlassian Email", "JIRA_EMAIL",
               placeholder="tumhara@email.com"),
            _f("api_token", "Jira API Token", "JIRA_API_TOKEN",
               secret=True, placeholder="API token"),
        ],
        "id.atlassian.com > Security > API tokens se token banao. Ye "
        "Atlassian Cloud ke liye hai; company Jira par admin permission "
        "lag sakti hai.",
        ["jira_search", "jira_issue", "jira_comment"],
        _t("{base_url}/rest/api/3/myself", auth_type="basic",
           username_key="email", password_key="api_token",
           headers={"Accept": "application/json"}),
    ),
    _c(
        "linear", "Linear", _DEV, "api_key",
        "Linear issues dekho aur approval ke baad banao/update karo.",
        [
            _f("api_key", "Linear API Key", "LINEAR_API_KEY", secret=True,
               placeholder="lin_api_..."),
        ],
        "Linear Settings > API me Personal API key banao. Key tumhare "
        "account jitni power rakhti hai, sambhal ke rakho.",
        ["linear_issues", "linear_create_issue"],
        _t("https://api.linear.app/graphql",
           auth_header="Authorization: {api_key}", method="POST",
           headers={"Content-Type": "application/json"},
           body='{"query": "{ viewer { id name } }"}'),
    ),
    _c(
        "supabase", "Supabase", _DEV, "api_key",
        "Apne Supabase project ka data padho, likhna approval ke baad.",
        [
            _f("url", "Supabase Project URL", "SUPABASE_URL",
               placeholder="https://xxxx.supabase.co"),
            _f("anon_key", "Supabase Anon Key", "SUPABASE_ANON_KEY",
               secret=True, placeholder="eyJ..."),
        ],
        "Supabase dashboard > Project Settings > API se URL aur anon "
        "key lo. Service-role key yahan mat daalo, wo RLS bypass kar "
        "deti hai; anon key ke saath Row Level Security on rakho.",
        ["supabase_query", "supabase_insert"],
        _t("{url}/auth/v1/health",
           auth_header="apikey: {anon_key}"),
    ),
    # ---------------- Chat, Social ----------------
    _c(
        "telegram", "Telegram", _CHAT, "token",
        "Telegram bot se Blanc ko phone par chalao, message bhejo.",
        [
            _f("bot_token", "Telegram Bot Token", "TELEGRAM_BOT_TOKEN",
               secret=True, placeholder="123456:ABC-..."),
            _f("allowed_user_id", "Tumhara Telegram User ID",
               "TELEGRAM_ALLOWED_USER_ID", placeholder="123456789",
               required=False),
        ],
        "Telegram par @BotFather ko /newbot bhejo, token milega. Apna "
        "numeric user id allowlist me daalo taaki sirf tum bot chala "
        "sako. Bot 24/7 chahiye to laptop on ya VPS lagega.",
        ["telegram_send", "telegram_bot"],
        _t("https://api.telegram.org/bot{bot_token}/getMe",
           auth_type="none"),
    ),
    _c(
        "whatsapp", "WhatsApp", _CHAT, "token",
        "Official WhatsApp Business Cloud API se message bhejo/pao.",
        [
            _f("token", "WhatsApp Access Token", "WHATSAPP_TOKEN",
               secret=True, placeholder="EAA..."),
            _f("phone_number_id", "Phone Number ID",
               "WHATSAPP_PHONE_NUMBER_ID", placeholder="1234567890"),
            _f("verify_token", "Webhook Verify Token",
               "WHATSAPP_VERIFY_TOKEN", secret=True,
               placeholder="apna banaya hua shabd", required=False),
            _f("app_secret", "Meta App Secret", "WHATSAPP_APP_SECRET",
               secret=True, placeholder="app secret", required=False),
            _f("allowed_numbers", "Allowed Numbers",
               "WHATSAPP_ALLOWED_NUMBERS",
               placeholder="91XXXXXXXXXX", required=False),
        ],
        "Meta for Developers me app banao, WhatsApp product jodo, "
        "phone number id aur token lo. Sach: personal number par "
        "unofficial automation WhatsApp rules ke khilaf hai, wo yahan "
        "nahi hai; message bhejne par Meta charges aur template "
        "approval lag sakta hai, aur permanent token ke liye System "
        "User banana padta hai.",
        ["whatsapp_send", "whatsapp_bot"],
        _t("https://graph.facebook.com/v21.0/{phone_number_id}",
           auth_header="Authorization: Bearer {token}"),
    ),
    _c(
        "discord", "Discord", _CHAT, "token",
        "Discord bot se channel me message bhejo aur padho.",
        [
            _f("bot_token", "Discord Bot Token", "DISCORD_BOT_TOKEN",
               secret=True, placeholder="bot token", required=False),
            _f("webhook_url", "Discord Webhook URL", "DISCORD_WEBHOOK_URL",
               secret=True, placeholder="https://discord.com/api/webhooks/...",
               required=False),
        ],
        "discord.com/developers me application banao, Bot tab se token "
        "lo, bot ko apne server me invite karo. Message padhne ke liye "
        "Message Content intent on karna pad sakta hai.",
        ["discord_send_webhook", "discord_channel_messages"],
        _t("https://discord.com/api/v10/users/@me",
           auth_header="Authorization: Bot {bot_token}"),
    ),
    _c(
        "slack", "Slack", _CHAT, "token",
        "Slack workspace me message bhejo aur channels dekho.",
        [
            _f("bot_token", "Slack Bot Token", "SLACK_BOT_TOKEN",
               secret=True, placeholder="xoxb-...", required=False),
            _f("webhook_url", "Slack Webhook URL", "SLACK_WEBHOOK_URL",
               secret=True, placeholder="https://hooks.slack.com/services/...",
               required=False),
        ],
        "api.slack.com/apps me app banao, Bot Token Scopes do, "
        "workspace me install karke xoxb token lo. Workspace admin ki "
        "approval lag sakti hai.",
        ["slack_send_webhook", "slack_channels"],
        _t("https://slack.com/api/auth.test",
           auth_header="Authorization: Bearer {bot_token}"),
    ),
    _c(
        "x", "X (Twitter)", _CHAT, "oauth",
        "X par post karo aur apna account dekho, approval ke baad post.",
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
        "developer.x.com par app banao, Read and Write permission ke "
        "saath 4 keys banao. Sach: X API ka free plan bahut limited "
        "hai, zyada use par paid plan lagega.",
        ["x_post", "x_me"],
        None,
    ),
    _c(
        "reddit", "Reddit", _CHAT, "oauth",
        "Reddit posts search karo, apne account se approval ke baad post.",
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
        "reddit.com/prefs/apps me script type app banao, client id/"
        "secret milega. Sach: Reddit API rules aur rate limit ka "
        "dhyaan rakho, spam par account ban ho sakta hai.",
        ["reddit_search", "reddit_post"],
        None,
    ),
    _c(
        "youtube", "YouTube", _CHAT, "api_key",
        "YouTube videos aur channels search karo.",
        [
            _f("api_key", "YouTube API Key", "YOUTUBE_API_KEY",
               secret=True, placeholder="AIza..."),
        ],
        "Google Cloud Console me YouTube Data API enable karke API key "
        "banao. Roz ka free quota hota hai, khatam ho to agle din "
        "reset hota hai.",
        ["youtube_search", "youtube_video"],
        _t("https://www.googleapis.com/youtube/v3/videos"
           "?part=id&chart=mostPopular&maxResults=1&key={api_key}",
           auth_type="none"),
    ),
    _c(
        "spotify", "Spotify", _CHAT, "oauth",
        "Spotify par gaane search karo, apni playlist dekho.",
        [
            _f("client_id", "Spotify Client ID", "SPOTIFY_CLIENT_ID",
               placeholder="client id"),
            _f("client_secret", "Spotify Client Secret",
               "SPOTIFY_CLIENT_SECRET", secret=True,
               placeholder="client secret"),
        ],
        "developer.spotify.com dashboard me app banao, client id/"
        "secret lo. Apni playlist/playback ke liye user OAuth login "
        "bhi lagega; playback control ke liye Premium chahiye hota hai.",
        ["spotify_search", "spotify_playlists"],
        None,
    ),
    # ---------------- Productivity ----------------
    _c(
        "notion", "Notion", _PROD, "token",
        "Notion pages search/padho, approval ke baad page banao.",
        [
            _f("token", "Notion Integration Token", "NOTION_TOKEN",
               secret=True, placeholder="ntn_... ya secret_..."),
        ],
        "notion.so/my-integrations me internal integration banao, "
        "token lo, phir jin pages par kaam karna hai unhe integration "
        "se share karo, warna wo dikhenge nahi.",
        ["notion_search", "notion_read", "notion_create_page"],
        _t("https://api.notion.com/v1/users/me",
           auth_header="Authorization: Bearer {token}",
           headers={"Notion-Version": "2022-06-28"}),
    ),
    _c(
        "trello", "Trello", _PROD, "api_key",
        "Trello boards/cards dekho, approval ke baad card banao.",
        [
            _f("api_key", "Trello API Key", "TRELLO_API_KEY",
               secret=True, placeholder="API key"),
            _f("token", "Trello Token", "TRELLO_TOKEN", secret=True,
               placeholder="token"),
        ],
        "trello.com/power-ups/admin me Power-Up banao, API key milegi, "
        "phir token generate karo. Token ko account jitni power milti "
        "hai, expiry ke saath banao.",
        ["trello_boards", "trello_cards", "trello_create_card"],
        _t("https://api.trello.com/1/members/me"
           "?key={api_key}&token={token}", auth_type="none"),
    ),
    _c(
        "todoist", "Todoist", _PROD, "token",
        "Todoist tasks dekho aur approval ke baad task jodo.",
        [
            _f("token", "Todoist API Token", "TODOIST_API_TOKEN",
               secret=True, placeholder="API token"),
        ],
        "Todoist Settings > Integrations > Developer me API token "
        "milega.",
        ["todoist_tasks", "todoist_add_task"],
        _t("https://api.todoist.com/rest/v2/projects",
           auth_header="Authorization: Bearer {token}"),
    ),
    _c(
        "airtable", "Airtable", _PROD, "token",
        "Airtable bases/records padho, likhna approval ke baad.",
        [
            _f("token", "Airtable Personal Access Token",
               "AIRTABLE_TOKEN", secret=True, placeholder="pat..."),
        ],
        "airtable.com/create/tokens se personal access token banao, "
        "sirf zaroori base aur scope do. Free plan par API limits "
        "lagti hain.",
        ["airtable_bases", "airtable_records", "airtable_create_record"],
        _t("https://api.airtable.com/v0/meta/whoami",
           auth_header="Authorization: Bearer {token}"),
    ),
    # ---------------- Bug Bounty ----------------
    _c(
        "hackerone", "HackerOne", _BOUNTY, "api_key",
        "HackerOne reports aur programs dekho, submit approval ke baad.",
        [
            _f("username", "HackerOne Username", "HACKERONE_USERNAME",
               placeholder="username"),
            _f("api_token", "HackerOne API Token", "HACKERONE_API_TOKEN",
               secret=True, placeholder="API token"),
        ],
        "HackerOne Settings > API Token se token banao. Sach: API "
        "access tumhare account/program par depend karta hai, har "
        "researcher ko har cheez API se nahi milti.",
        ["hackerone_reports", "hackerone_programs"],
        _t("https://api.hackerone.com/v1/hackers/me", auth_type="basic",
           username_key="username", password_key="api_token",
           headers={"Accept": "application/json"}),
    ),
    _c(
        "bugcrowd", "Bugcrowd", _BOUNTY, "token",
        "Bugcrowd submissions track karo, guided submit me madad.",
        [
            _f("api_token", "Bugcrowd API Token", "BUGCROWD_API_TOKEN",
               secret=True, placeholder="API token", required=False),
        ],
        "Bugcrowd API access plan aur program par depend karta hai; "
        "token mile to yahan daalo, na mile to bhi tracker aur guided "
        "submit link chalega. Koi nakli API ka vaada nahi hai.",
        ["bugcrowd_tracker", "bugcrowd_guided_submit"],
        None,
    ),
    _c(
        "patchstack", "Patchstack", _BOUNTY, "none",
        "Patchstack par guided submit aur apni reports ka tracker.",
        [],
        "Key nahi chahiye. Sach: Patchstack ki public submit API "
        "researchers ke liye nahi hai, isliye Blanc guided link kholega "
        "aur tumhari reports ka tracker rakhega, khud submit nahi "
        "karega. Submit tumhe site par khud karna hoga.",
        ["patchstack_guided_submit", "patchstack_tracker"],
        None,
    ),
    _c(
        "wordfence", "Wordfence", _BOUNTY, "none",
        "Wordfence par guided submit aur apni reports ka tracker.",
        [],
        "Key nahi chahiye. Sach: Wordfence ki public submit API nahi "
        "hai, isliye Blanc guided link kholega aur tracker rakhega, "
        "khud submit nahi karega. Submit tumhe site par khud karna "
        "hoga.",
        ["wordfence_guided_submit", "wordfence_tracker"],
        None,
    ),
    # ---------------- Generic ----------------
    _c(
        "webhook", "Webhook", _GENERIC, "webhook",
        "Kisi bhi webhook URL par approval ke baad data bhejo.",
        [
            _f("url", "Webhook URL", "WEBHOOK_URL", secret=True,
               placeholder="https://..."),
            _f("secret", "Webhook Secret (agar hai)", "WEBHOOK_SECRET",
               secret=True, placeholder="secret", required=False),
        ],
        "Jis service ko data bhejna hai wahan se webhook URL lo (jaise "
        "Discord/Slack channel webhook ya apna server). URL me aksar "
        "secret chhupa hota hai, isliye use key ki tarah sambhalo. "
        "Bhejna hamesha approval ke baad hoga.",
        ["webhook_send"],
        None,
    ),
    _c(
        "rss", "RSS Feeds", _GENERIC, "none",
        "Kisi bhi RSS/Atom feed ki taza khabrein padho.",
        [],
        "Key nahi chahiye. Bas feed ka URL do, Blanc padh kar "
        "suna dega.",
        ["rss_read"],
        None,
    ),
    _c(
        "weather", "Weather", _GENERIC, "none",
        "Kisi sheher ka mausam batao.",
        [],
        "Key nahi chahiye. Free public mausam data use hota hai, "
        "kabhi kabhi thoda purana ho sakta hai.",
        ["weather_now", "weather_forecast"],
        None,
    ),
    _c(
        "crypto_price", "Crypto Price", _GENERIC, "none",
        "Crypto coins ki live keemat dekho (sirf jaankari, trading nahi).",
        [],
        "Key nahi chahiye. Ye sirf keemat dekhne ke liye hai, real "
        "paisa lagana ya trade karna isse nahi hota.",
        ["crypto_price"],
        None,
    ),
]

_BY_ID = {entry["id"]: entry for entry in CATALOG}
_FALSE_VALUES = {"0", "false", "no", "off", "band"}


# ---------------------------------------------------------------------------
# Chhote helpers
# ---------------------------------------------------------------------------

def mask_secret(value):
    """Secret ko ****last4 bana kar dikhao. Khali ho to khali."""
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
    """Text me kahin secret aa gaya ho to use mask kar do."""
    if not text:
        return text
    out = str(text)
    for secret in secrets:
        if secret and len(str(secret)) >= 4:
            out = out.replace(str(secret), mask_secret(secret))
    return out


# ---------------------------------------------------------------------------
# .env file padhna / likhna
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
    """'.env' file ko dict me padho. File na ho to khali dict."""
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
    """'.env' me values likho, baaki lines/comments waise ke waise.

    Khali value wali key file se hata di jati hai. Nayi key file ke
    aakhir me judti hai.
    """
    updates = {}
    for key, value in (values or {}).items():
        if not _ENV_KEY_RE.match(str(key)):
            raise ValueError("Galat env key naam: %s" % key)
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
                continue  # duplicate line hata do
            seen.add(key)
            if updates[key] == "":
                continue  # khali value = key hatao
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
# Catalog dekhna / save / disconnect / enable
# ---------------------------------------------------------------------------

def get_catalog(env=None, custom_store_path=None):
    """Catalog ki copy, har entry ke status ke saath. Secret masked hi."""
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
                               or "Tumhara banaya hua custom connector.",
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
                "setup": "Ye tumhara custom connector hai. Base URL: %s"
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
    """Connector ke fields '.env' me save karo.

    Masked value (**** se shuru) ignore hoti hai, taaki UI dobara save
    kare to asli secret overwrite na ho. Khali value key hata deti hai.
    """
    entry = _BY_ID.get(connector_id)
    if entry is None:
        raise ValueError("Connector nahi mila: %s" % connector_id)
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
                "Is connector me aisa field nahi hai: %s" % key)
        value = "" if value is None else str(value).strip()
        if value.startswith("****"):
            continue  # masked hai, asli secret chhuo mat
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
    """Connector ki saari keys aur enabled flag '.env' se hatao."""
    entry = _BY_ID.get(connector_id)
    if entry is None:
        return False
    updates = {field["env_key"]: "" for field in entry["fields"]}
    updates["CONN_%s_ENABLED" % connector_id.upper()] = ""
    write_env_values(env_path, updates)
    return True


def set_connector_enabled(env_path, connector_id, enabled):
    """Connector on/off karo. Off matlab tools use nahi honge."""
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
    """'{field}' placeholders ko values se badlo."""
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
    """Connector ki key live check karo. Secret result me kabhi nahi."""
    entry = _BY_ID.get(connector_id)
    if entry is None:
        return {"ok": False, "configured": False,
                "message": "Connector nahi mila: %s" % connector_id}
    if env is None:
        env = dict(os.environ)

    if entry["auth"] == "none":
        return {"ok": True, "configured": True,
                "message": "Is connector ko key nahi chahiye, ready hai."}

    values = {f["key"]: _field_value(env, f) for f in entry["fields"]}
    missing = [f["label"] for f in _required_fields(entry)
               if not values.get(f["key"])]
    if missing:
        return {
            "ok": False,
            "configured": False,
            "message": "Pehle ye bharo: %s. Uske baad test hoga."
                       % ", ".join(missing),
        }

    if entry["fields"] and not any(values.values()):
        return {
            "ok": False,
            "configured": False,
            "message": "Pehle ye bharo: %s. Uske baad test hoga."
                       % ", ".join(f["label"] for f in entry["fields"]),
        }

    spec = entry.get("test")
    if not spec:
        return {
            "ok": False,
            "configured": True,
            "message": "Configured hai, live test is connector ke tool "
                       "se hoga.",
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
            "message": "Configured hai, live test is connector ke tool "
                       "se hoga.",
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
        # Error ki detail me URL/secret ho sakta hai, isliye nahi dikhate.
        return {
            "ok": False,
            "configured": True,
            "message": "Network error aaya. Internet aur setup check "
                       "karke dobara try karo.",
        }

    ok = status in spec.get("ok_statuses", [200])
    if ok:
        message = "Live test pass ho gaya, key kaam kar rahi hai."
    else:
        message = ("Live test fail hua (status %s). Key aur permission "
                   "check karo." % status)
    return {"ok": ok, "configured": True, "status": status,
            "message": _scrub(message, secrets)}


# ---------------------------------------------------------------------------
# Custom connectors (apni API jodo)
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
        raise ValueError("Custom connector file kharab hai, padh nahi "
                         "paaya: %s" % store_path)
    if isinstance(data, dict):
        data = data.get("connectors", [])
    if not isinstance(data, list):
        raise ValueError("Custom connector file ka format galat hai.")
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
    """Naya custom connector save karo (ya same naam wala update karo).

    Secret sirf store file me rehta hai, return me masked hi aata hai.
    Masked secret dobara bhejo to purana secret bacha rehta hai.
    """
    spec = spec or {}
    name = str(spec.get("name", "")).strip()
    if not name:
        raise ValueError("Custom connector ka naam zaroor do.")
    slug = _slug(name)
    if not slug:
        raise ValueError("Naam me kam se kam ek akshar ya number rakho.")

    base_url = str(spec.get("base_url", "")).strip().rstrip("/")
    parsed = urllib.parse.urlparse(base_url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("Base URL http:// ya https:// se shuru hona "
                         "chahiye, jaise https://api.example.com")

    auth_type = str(spec.get("auth_type", "none")).strip().lower()
    if auth_type not in _CUSTOM_AUTH_TYPES:
        raise ValueError("auth_type in me se ek rakho: %s"
                         % ", ".join(sorted(_CUSTOM_AUTH_TYPES)))
    auth_header_name = str(
        spec.get("auth_header_name") or "X-API-Key").strip()
    if not _HEADER_NAME_RE.match(auth_header_name):
        raise ValueError("Auth header ka naam galat hai: %s"
                         % auth_header_name)

    endpoints_in = spec.get("endpoints") or []
    if not isinstance(endpoints_in, list) or not endpoints_in:
        raise ValueError("Kam se kam ek endpoint zaroor do.")
    endpoints = []
    seen_names = set()
    for raw in endpoints_in:
        if not isinstance(raw, dict):
            raise ValueError("Har endpoint ek dict hona chahiye.")
        ep_name = _slug(raw.get("name", ""))
        if not ep_name:
            raise ValueError("Har endpoint ka naam zaroor do.")
        if ep_name in seen_names:
            raise ValueError("Endpoint naam duplicate hai: %s" % ep_name)
        seen_names.add(ep_name)
        method = str(raw.get("method", "GET")).strip().upper()
        if method not in _CUSTOM_METHODS:
            raise ValueError("Endpoint method galat hai: %s" % method)
        path = str(raw.get("path", "")).strip()
        if not path:
            raise ValueError("Endpoint %s ka path zaroor do." % ep_name)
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
        raise ValueError("Is auth type ke liye secret/API key zaroor do.")
    if auth_type == "basic" and not username:
        raise ValueError("Basic auth ke liye username zaroor do.")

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
    """Saare custom connectors, secret sirf masked."""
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
    """Custom connector ka endpoint call karo.

    Path ke {param} params se bharte hain, bache hue params query
    string ban jate hain. Likhne wale method (POST/PUT/PATCH/DELETE)
    approval ke bina bilkul nahi chalte.
    """
    record = next(
        (c for c in _load_custom_store(store_path)
         if c.get("id") == custom_id), None)
    if record is None:
        return {"ok": False, "status": None, "text": "",
                "message": "Custom connector nahi mila: %s" % custom_id}
    endpoint = next(
        (ep for ep in record.get("endpoints", [])
         if ep.get("name") == endpoint_name), None)
    if endpoint is None:
        return {"ok": False, "status": None, "text": "",
                "message": "Endpoint nahi mila: %s" % endpoint_name}

    method = str(endpoint.get("method", "GET")).upper()
    if method in _WRITE_METHODS:
        action = ("Custom connector '%s' ke endpoint '%s' par %s "
                  "request bheju?" % (record.get("name", custom_id),
                                      endpoint_name, method))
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
                "message": "Approval nahi mila, isliye %s request "
                           "nahi bheji." % method,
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
            "message": "Network error aaya. Internet aur base URL "
                       "check karke dobara try karo.",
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
    """Kitne ready/configured/baki hain, aur har ek ki chhoti list."""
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
