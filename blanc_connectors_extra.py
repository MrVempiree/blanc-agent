"""Blanc extra connectors - more platforms (Outlook, Sheets, Dropbox, GitLab, ...).

Standard library only, lightweight for a Windows 8GB laptop. Rules:
- All keys come only from the env dict; never hardcoded, never in
  output/logs (scrubbed if echoed back).
- Every write/send/post/delete tool goes through the approval gate:
  without approve(action) returning True, no transport call happens.
- Read tools run without approval. Some read APIs use POST (Dropbox
  list_folder, Notion search, Linear GraphQL, Jira JQL search) - they
  only read, so they count as read tools, as noted in their descriptions.
- Missing config does not crash: "connect ... from the Connectors page first".
- There is no trading connector. crypto_price is only the Kraken public
  ticker, for paper trading / analysis.
- No fake API for Patchstack/Wordfence/Bugcrowd - guided steps are
  provided, and submission happens on the real website.

Public API:
    TOOL_SPECS: list of {name, connector_id, description, parameters, write}
    execute_connector_tool(tool_name, args, env, approve=None, transport=None) -> str
        transport(method, url, headers, body_bytes) -> (status, text)
        approve(action_str) -> bool  (required for write tools)
"""

import base64
import imaplib
import json
import re
import smtplib
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from email.message import EmailMessage

# ------------------------------------------------------------------ specs


def _p(type_, description):
    return {"type": type_, "description": description}


def _params(properties, required=()):
    return {
        "type": "object",
        "properties": properties,
        "required": list(required),
    }


def _spec(name, connector_id, description, parameters, write):
    return {
        "name": name,
        "connector_id": connector_id,
        "description": description,
        "parameters": parameters,
        "write": bool(write),
    }


TOOL_SPECS = [
    # ---- generic (catalog) ----
    _spec("connector_list", "generic",
          "List all connectors - which platforms can be connected and which tools exist. Read-only.",
          _params({}), False),
    _spec("connector_status", "generic",
          "Show connector status - which are connected and which are not (keys are never shown). Pass connector_id for just that one.",
          _params({"connector_id": _p("string", "Optional: one connector id, e.g. gitlab")}), False),
    _spec("connector_call", "generic",
          "Call a custom connector (one added in the catalog). It can do anything, so approval is required.",
          _params({
              "connector_id": _p("string", "Custom connector id"),
              "action": _p("string", "Custom connector action/tool name"),
              "args": _p("object", "Action arguments"),
          }, ["connector_id", "action"]), True),
    # ---- outlook ----
    _spec("outlook_mail_search", "outlook_imap",
          "Search Outlook mail via IMAP (subject/text). Env: OUTLOOK_IMAP_USER, OUTLOOK_IMAP_PASSWORD, "
          "OUTLOOK_IMAP_HOST optional (default outlook.office365.com). Note: Microsoft requires an "
          "app password or OAuth on many accounts; the normal password may be disabled.",
          _params({
              "query": _p("string", "Search term; leave empty for the newest mail"),
              "limit": _p("integer", "How many mail, default 5"),
          }), False),
    _spec("outlook_mail_send", "outlook_imap",
          "Send mail via Outlook SMTP. Approval required. Env: OUTLOOK_IMAP_USER, OUTLOOK_IMAP_PASSWORD, "
          "OUTLOOK_SMTP_HOST optional (default smtp.office365.com).",
          _params({
              "to": _p("string", "Recipient (email)"),
              "subject": _p("string", "Subject"),
              "body": _p("string", "Mail text"),
          }, ["to", "subject", "body"]), True),
    # ---- google sheets ----
    _spec("sheets_read", "google_sheets",
          "Read values from a Google Sheet. Env: GOOGLE_SHEETS_TOKEN (OAuth) or GOOGLE_SHEETS_API_KEY "
          "(public sheets only). spreadsheet_id is in the sheet URL.",
          _params({
              "spreadsheet_id": _p("string", "Sheet ID (from the URL)"),
              "range": _p("string", "Range, e.g. Sheet1!A1:D20, default A1:Z100"),
          }, ["spreadsheet_id"]), False),
    _spec("sheets_append", "google_sheets",
          "Append new rows to a Google Sheet. Approval required. Env: GOOGLE_SHEETS_TOKEN is required; "
          "writing with an API key is not possible.",
          _params({
              "spreadsheet_id": _p("string", "Sheet ID"),
              "range": _p("string", "Range, e.g. Sheet1!A1, default A1"),
              "values": _p("array", "List of rows, each row a list of values: [[\"a\",1],[\"b\",2]]"),
              "row": _p("array", "For a single row, pass this instead: [\"a\", 1]"),
          }, ["spreadsheet_id"]), True),
    # ---- dropbox ----
    _spec("dropbox_list", "dropbox",
          "List files in a Dropbox folder. Env: DROPBOX_TOKEN. Note: the Dropbox API does this via POST "
          "(list_folder), but it is read-only, so no approval is required.",
          _params({
              "path": _p("string", "Folder path, e.g. /Documents; empty means root"),
              "recursive": _p("boolean", "Include subfolders too, default false"),
          }), False),
    _spec("dropbox_upload_text", "dropbox",
          "Upload a text file to Dropbox. Approval required. Env: DROPBOX_TOKEN.",
          _params({
              "path": _p("string", "File path, e.g. /notes/blanc.txt"),
              "text": _p("string", "File text content"),
          }, ["path", "text"]), True),
    # ---- gitlab ----
    _spec("gitlab_projects", "gitlab",
          "List your GitLab projects. Env: GITLAB_TOKEN, GITLAB_BASE_URL optional (default https://gitlab.com).",
          _params({"limit": _p("integer", "How many projects, default 20")}), False),
    _spec("gitlab_create_issue", "gitlab",
          "Create an issue in a GitLab project. Approval required. Env: GITLAB_TOKEN. project_id is a number or namespace/project path.",
          _params({
              "project_id": _p("string", "Project id or namespace/project"),
              "title": _p("string", "Issue title"),
              "description": _p("string", "Issue details"),
          }, ["project_id", "title"]), True),
    # ---- bitbucket ----
    _spec("bitbucket_repos", "bitbucket",
          "List Bitbucket repos. Env: BITBUCKET_USERNAME, BITBUCKET_APP_PASSWORD. "
          "Without a workspace, your member repos are returned.",
          _params({
              "workspace": _p("string", "Optional workspace name"),
              "limit": _p("integer", "How many repos, default 20"),
          }), False),
    # ---- jira ----
    _spec("jira_search", "jira",
          "Search Jira issues with JQL. Env: JIRA_BASE_URL, JIRA_EMAIL, JIRA_API_TOKEN. "
          "Note: Jira's new search endpoint is POST but read-only, so no approval is required.",
          _params({
              "jql": _p("string", "JQL query, e.g. assignee = currentUser() ORDER BY updated DESC"),
              "limit": _p("integer", "How many issues, default 20"),
          }, ["jql"]), False),
    _spec("jira_create_issue", "jira",
          "Create a Jira issue. Approval required. Env: JIRA_BASE_URL, JIRA_EMAIL, JIRA_API_TOKEN.",
          _params({
              "project_key": _p("string", "Project key, e.g. ABC"),
              "summary": _p("string", "Issue summary/title"),
              "description": _p("string", "Details (optional)"),
              "issue_type": _p("string", "Task/Bug/Story, default Task"),
          }, ["project_key", "summary"]), True),
    # ---- linear ----
    _spec("linear_issues", "linear",
          "List Linear issues (GraphQL POST, read-only). Env: LINEAR_API_KEY.",
          _params({"limit": _p("integer", "How many issues, default 20")}), False),
    _spec("linear_create_issue", "linear",
          "Create a Linear issue. Approval required. Env: LINEAR_API_KEY. team_id is required.",
          _params({
              "team_id": _p("string", "Linear team ID"),
              "title": _p("string", "Issue title"),
              "description": _p("string", "Details (optional)"),
          }, ["team_id", "title"]), True),
    # ---- discord ----
    _spec("discord_send_webhook", "discord",
          "Send a message to a Discord channel via webhook. Approval required. Env: DISCORD_WEBHOOK_URL (secret; never shown).",
          _params({
              "content": _p("string", "Message text"),
              "username": _p("string", "Optional display name"),
          }, ["content"]), True),
    _spec("discord_channel_messages", "discord",
          "Read recent messages in a Discord channel (bot token). Env: DISCORD_BOT_TOKEN. The bot must be in that server/channel.",
          _params({
              "channel_id": _p("string", "Channel ID"),
              "limit": _p("integer", "How many messages, default 20"),
          }, ["channel_id"]), False),
    # ---- slack ----
    _spec("slack_send_webhook", "slack",
          "Send a message to a Slack channel via webhook. Approval required. Env: SLACK_WEBHOOK_URL (secret).",
          _params({"text": _p("string", "Message text")}, ["text"]), True),
    _spec("slack_channels", "slack",
          "List Slack channels. Env: SLACK_BOT_TOKEN.",
          _params({"limit": _p("integer", "How many channels, default 100")}), False),
    # ---- reddit ----
    _spec("reddit_search", "reddit",
          "Search Reddit (app-only OAuth). Env: REDDIT_CLIENT_ID, REDDIT_CLIENT_SECRET, REDDIT_USER_AGENT optional.",
          _params({
              "query": _p("string", "Search term"),
              "limit": _p("integer", "How many results, default 10"),
              "subreddit": _p("string", "Optional: only within this subreddit"),
          }, ["query"]), False),
    _spec("reddit_post", "reddit",
          "Post to Reddit. Approval required. This also needs a script-type app plus REDDIT_USERNAME/REDDIT_PASSWORD "
          "in env; otherwise you get a clear error - never a fake success.",
          _params({
              "subreddit": _p("string", "Subreddit name, without r/"),
              "title": _p("string", "Post title"),
              "text": _p("string", "Post text"),
          }, ["subreddit", "title"]), True),
    # ---- youtube ----
    _spec("youtube_search", "youtube",
          "Search YouTube videos. Env: YOUTUBE_API_KEY.",
          _params({
              "query": _p("string", "Search term"),
              "limit": _p("integer", "How many results, default 10"),
          }, ["query"]), False),
    _spec("youtube_channel", "youtube",
          "YouTube channel information (subscribers, videos). Env: YOUTUBE_API_KEY. Pass channel_id or a handle (@name).",
          _params({
              "channel_id": _p("string", "Channel ID (UC...)"),
              "handle": _p("string", "Handle, e.g. @MrVempiree"),
          }), False),
    # ---- spotify ----
    _spec("spotify_search", "spotify",
          "Search songs/artists on Spotify (app-only token). Env: SPOTIFY_CLIENT_ID, SPOTIFY_CLIENT_SECRET.",
          _params({
              "query": _p("string", "Search term"),
              "type": _p("string", "track/artist/album/playlist, default track"),
              "limit": _p("integer", "How many results, default 10"),
          }, ["query"]), False),
    # ---- notion ----
    _spec("notion_search", "notion",
          "Search Notion pages/databases. POST, but read-only. Env: NOTION_TOKEN. "
          "Pages must be shared with the integration or nothing will show.",
          _params({
              "query": _p("string", "Search term; empty means everything"),
              "limit": _p("integer", "How many results, default 10"),
          }), False),
    _spec("notion_create_page", "notion",
          "Create a Notion page. Approval required. Env: NOTION_TOKEN. Pass parent_page_id (inside a page) or database_id.",
          _params({
              "title": _p("string", "Page title"),
              "parent_page_id": _p("string", "Parent page ID"),
              "database_id": _p("string", "Database ID (instead of parent_page_id)"),
              "title_property": _p("string", "Title property name in the database, default Name"),
              "text": _p("string", "First paragraph inside the page (optional)"),
          }, ["title"]), True),
    # ---- trello ----
    _spec("trello_boards", "trello",
          "List Trello boards. Env: TRELLO_API_KEY, TRELLO_TOKEN.",
          _params({}), False),
    _spec("trello_create_card", "trello",
          "Create a card in a Trello list. Approval required. Env: TRELLO_API_KEY, TRELLO_TOKEN. list_id comes from the board.",
          _params({
              "list_id": _p("string", "List ID"),
              "name": _p("string", "Card name"),
              "description": _p("string", "Card details (optional)"),
          }, ["list_id", "name"]), True),
    # ---- todoist ----
    _spec("todoist_tasks", "todoist",
          "List active Todoist tasks. Env: TODOIST_TOKEN.",
          _params({"project_id": _p("string", "Optional project id filter")}), False),
    _spec("todoist_add_task", "todoist",
          "Add a Todoist task. Approval required. Env: TODOIST_TOKEN.",
          _params({
              "content": _p("string", "The task text"),
              "description": _p("string", "Details (optional)"),
              "due_string": _p("string", "When, e.g. tomorrow 5pm (optional)"),
              "project_id": _p("string", "Optional project id"),
          }, ["content"]), True),
    # ---- airtable ----
    _spec("airtable_list_records", "airtable",
          "Read records from an Airtable table. Env: AIRTABLE_TOKEN. base_id starts with app...",
          _params({
              "base_id": _p("string", "Base ID"),
              "table": _p("string", "Table name or ID"),
              "limit": _p("integer", "How many records, default 20"),
          }, ["base_id", "table"]), False),
    _spec("airtable_create_record", "airtable",
          "Create an Airtable record. Approval required. Env: AIRTABLE_TOKEN. fields is a column-name -> value dict.",
          _params({
              "base_id": _p("string", "Base ID"),
              "table": _p("string", "Table name or ID"),
              "fields": _p("object", "Column name -> value"),
          }, ["base_id", "table", "fields"]), True),
    # ---- supabase ----
    _spec("supabase_select", "supabase",
          "Read rows from a Supabase table (REST). Env: SUPABASE_URL, SUPABASE_KEY. WARNING: the service_role key "
          "bypasses RLS - use the anon key plus an RLS policy where possible, and never share the service key.",
          _params({
              "table": _p("string", "Table name"),
              "select": _p("string", "Columns, default *"),
              "limit": _p("integer", "How many rows, default 20"),
              "filter": _p("string", "Optional PostgREST filter, e.g. id=eq.5"),
          }, ["table"]), False),
    _spec("supabase_insert", "supabase",
          "Insert a row into a Supabase table. Approval required. Env: SUPABASE_URL, SUPABASE_KEY (the service_role key bypasses RLS; handle with care).",
          _params({
              "table": _p("string", "Table name"),
              "record": _p("object", "Column -> value dict"),
          }, ["table", "record"]), True),
    # ---- hackerone ----
    _spec("hackerone_programs", "hackerone",
          "List HackerOne programs. Env: HACKERONE_USERNAME, HACKERONE_TOKEN (create the API token in settings).",
          _params({"limit": _p("integer", "How many programs, default 25")}), False),
    _spec("hackerone_reports", "hackerone",
          "List/status of your HackerOne reports. Env: HACKERONE_USERNAME, HACKERONE_TOKEN.",
          _params({"limit": _p("integer", "How many reports, default 25")}), False),
    # ---- bugcrowd / patchstack / wordfence (guided, no fake API) ----
    _spec("bugcrowd_status", "bugcrowd",
          "Bugcrowd status. Honestly: the public API for researchers is very limited. With BUGCROWD_TOKEN in env, "
          "the API is tried; otherwise you get guided steps to check on the website. Never a fake success.",
          _params({}), False),
    _spec("patchstack_guide", "patchstack",
          "Guided steps to submit a WordPress plugin vulnerability on Patchstack. There is no API submission - "
          "the actual submission happens on the Patchstack website; Blanc gives steps for the tracker entry.",
          _params({
              "plugin": _p("string", "Optional plugin name/slug"),
              "vuln_type": _p("string", "Optional vulnerability type"),
          }), False),
    _spec("wordfence_guide", "wordfence",
          "Guided steps to report a WordPress vulnerability to Wordfence. There is no API submission - the actual report "
          "goes through Wordfence's official disclosure route; Blanc gives tracker steps.",
          _params({
              "plugin": _p("string", "Optional plugin name/slug"),
              "vuln_type": _p("string", "Optional vulnerability type"),
          }), False),
    # ---- webhook / rss / weather / crypto ----
    _spec("webhook_send", "webhook",
          "Send a webhook POST to any URL (n8n, Make, your own server...). Approval required; the URL host is shown.",
          _params({
              "url": _p("string", "Webhook URL (https)"),
              "payload": _p("object", "JSON payload"),
              "text": _p("string", "Plain text instead of a payload"),
              "headers": _p("object", "Optional extra headers"),
          }, ["url"]), True),
    _spec("rss_read", "rss",
          "Read an RSS/Atom feed - titles and links of the latest posts. No key required.",
          _params({
              "url": _p("string", "Feed URL"),
              "limit": _p("integer", "How many items, default 10"),
          }, ["url"]), False),
    _spec("weather_now", "weather",
          "Current weather (Open-Meteo, no key). Without latitude/longitude, the default is the approximate "
          "coordinates of Bareilly, UP (28.367, 79.4304) - this is a default, not your actual location.",
          _params({
              "latitude": _p("number", "Latitude, default 28.367 (Bareilly approx)"),
              "longitude": _p("number", "Longitude, default 79.4304 (Bareilly approx)"),
              "timezone": _p("string", "Timezone, default Asia/Kolkata"),
          }), False),
    _spec("crypto_price", "crypto_price",
          "Public crypto price (Kraken ticker, read-only). This is only for paper trading / analysis - "
          "Blanc never does real trading, and there is no trading connector.",
          _params({"pair": _p("string", "Pair, e.g. XBTUSD, ETHUSD, or BTC; default XBTUSD")}), False),
]

_SPEC_BY_NAME = {spec["name"]: spec for spec in TOOL_SPECS}

CONNECTOR_IDS = sorted({spec["connector_id"] for spec in TOOL_SPECS})

_DISPLAY = {
    "generic": "Connectors",
    "outlook_imap": "Outlook",
    "google_sheets": "Google Sheets",
    "dropbox": "Dropbox",
    "gitlab": "GitLab",
    "bitbucket": "Bitbucket",
    "jira": "Jira",
    "linear": "Linear",
    "discord": "Discord",
    "slack": "Slack",
    "reddit": "Reddit",
    "youtube": "YouTube",
    "spotify": "Spotify",
    "notion": "Notion",
    "trello": "Trello",
    "todoist": "Todoist",
    "airtable": "Airtable",
    "supabase": "Supabase",
    "hackerone": "HackerOne",
    "bugcrowd": "Bugcrowd",
    "patchstack": "Patchstack",
    "wordfence": "Wordfence",
    "webhook": "Webhook",
    "rss": "RSS",
    "weather": "Weather",
    "crypto_price": "Crypto Price",
}

# Env groups per tool: one key from each group must be present.
_ENV_REQUIREMENTS = {
    "outlook_mail_search": [("OUTLOOK_IMAP_USER", "OUTLOOK_EMAIL"),
                            ("OUTLOOK_IMAP_PASSWORD", "OUTLOOK_PASSWORD")],
    "outlook_mail_send": [("OUTLOOK_IMAP_USER", "OUTLOOK_EMAIL"),
                          ("OUTLOOK_IMAP_PASSWORD", "OUTLOOK_PASSWORD")],
    "sheets_read": [("GOOGLE_SHEETS_TOKEN", "GOOGLE_SHEETS_API_KEY")],
    "sheets_append": [("GOOGLE_SHEETS_TOKEN",)],
    "dropbox_list": [("DROPBOX_TOKEN",)],
    "dropbox_upload_text": [("DROPBOX_TOKEN",)],
    "gitlab_projects": [("GITLAB_TOKEN",)],
    "gitlab_create_issue": [("GITLAB_TOKEN",)],
    "bitbucket_repos": [("BITBUCKET_USERNAME",), ("BITBUCKET_APP_PASSWORD",)],
    "jira_search": [("JIRA_BASE_URL",), ("JIRA_EMAIL",), ("JIRA_API_TOKEN",)],
    "jira_create_issue": [("JIRA_BASE_URL",), ("JIRA_EMAIL",), ("JIRA_API_TOKEN",)],
    "linear_issues": [("LINEAR_API_KEY",)],
    "linear_create_issue": [("LINEAR_API_KEY",)],
    "discord_send_webhook": [("DISCORD_WEBHOOK_URL",)],
    "discord_channel_messages": [("DISCORD_BOT_TOKEN",)],
    "slack_send_webhook": [("SLACK_WEBHOOK_URL",)],
    "slack_channels": [("SLACK_BOT_TOKEN",)],
    "reddit_search": [("REDDIT_CLIENT_ID",), ("REDDIT_CLIENT_SECRET",)],
    "reddit_post": [("REDDIT_CLIENT_ID",), ("REDDIT_CLIENT_SECRET",),
                    ("REDDIT_USERNAME",), ("REDDIT_PASSWORD",)],
    "youtube_search": [("YOUTUBE_API_KEY",)],
    "youtube_channel": [("YOUTUBE_API_KEY",)],
    "spotify_search": [("SPOTIFY_CLIENT_ID",), ("SPOTIFY_CLIENT_SECRET",)],
    "notion_search": [("NOTION_TOKEN",)],
    "notion_create_page": [("NOTION_TOKEN",)],
    "trello_boards": [("TRELLO_API_KEY",), ("TRELLO_TOKEN",)],
    "trello_create_card": [("TRELLO_API_KEY",), ("TRELLO_TOKEN",)],
    "todoist_tasks": [("TODOIST_TOKEN",)],
    "todoist_add_task": [("TODOIST_TOKEN",)],
    "airtable_list_records": [("AIRTABLE_TOKEN",)],
    "airtable_create_record": [("AIRTABLE_TOKEN",)],
    "supabase_select": [("SUPABASE_URL",), ("SUPABASE_KEY",)],
    "supabase_insert": [("SUPABASE_URL",), ("SUPABASE_KEY",)],
    "hackerone_programs": [("HACKERONE_USERNAME",), ("HACKERONE_TOKEN",)],
    "hackerone_reports": [("HACKERONE_USERNAME",), ("HACKERONE_TOKEN",)],
}

# One-of-alternatives argument groups (checked before approval).
_ARG_ALTERNATIVES = {
    "sheets_append": [("values", "row")],
    "youtube_channel": [("channel_id", "handle")],
    "notion_create_page": [("parent_page_id", "database_id")],
    "webhook_send": [("payload", "text")],
}

_SECRET_KEY_RE = re.compile(
    r"(TOKEN|SECRET|PASSWORD|PASSWD|API_?KEY|_KEY$|WEBHOOK|AUTH|CREDENTIAL|PRIVATE)",
    re.IGNORECASE,
)
# Scrub token-like values even if echoed in JSON/text.
_SECRET_FIELD_RE = re.compile(
    r'("(?:access_token|refresh_token|token|password|secret|api_key|apikey|'
    r'authorization)"\s*:\s*")[^"]*(")',
    re.IGNORECASE,
)


# ------------------------------------------------------------------ helpers


def _env(env, *keys):
    for key in keys:
        value = (env or {}).get(key, "")
        if isinstance(value, str):
            value = value.strip()
        if value:
            return value
    return ""


def _secret_variants(value):
    """Parts of a secret that could be echoed on their own.

    Scrubbing the whole webhook URL is not enough - if the server echoes
    only the final token segment, that must be blocked too. Query values too.
    """
    variants = [value]
    if "://" in value:
        parsed = urllib.parse.urlparse(value)
        segments = [s for s in parsed.path.split("/") if s]
        if segments and len(segments[-1]) >= 6:
            variants.append(urllib.parse.unquote(segments[-1]))
        for _key, values in urllib.parse.parse_qs(parsed.query).items():
            variants.extend(v for v in values if len(v) >= 4)
    return variants


def _collect_secrets(env, args):
    secrets = []
    for key, value in (env or {}).items():
        if isinstance(value, str) and len(value.strip()) >= 4 and _SECRET_KEY_RE.search(str(key)):
            secrets.extend(_secret_variants(value.strip()))

    def walk(node, key_hint=""):
        if isinstance(node, dict):
            for k, v in node.items():
                walk(v, str(k))
        elif isinstance(node, (list, tuple)):
            for item in node:
                walk(item, key_hint)
        elif isinstance(node, str) and len(node) >= 4 and _SECRET_KEY_RE.search(key_hint):
            secrets.extend(_secret_variants(node))
        elif isinstance(node, str) and "://" in node:
            # A URL query may contain a token (webhook URL) - scrub echoes.
            parsed = urllib.parse.urlparse(node)
            for _key, values in urllib.parse.parse_qs(parsed.query).items():
                secrets.extend(v for v in values if len(v) >= 4)

    walk(args or {})
    # Longest first, so a short fragment does not half-cut a longer one.
    return sorted(set(secrets), key=len, reverse=True)


def _scrub(text, secrets):
    out = str(text if text is not None else "")
    for secret in secrets or []:
        if secret and len(secret) >= 4:
            out = out.replace(secret, "***")
    out = _SECRET_FIELD_RE.sub(r"\1***\2", out)
    # Scrub key/token values echoed in a URL query.
    out = re.sub(r"([?&](?:key|token|api_key|access_token)=)[^&\s\"']+",
                 r"\1***", out, flags=re.IGNORECASE)
    return out


def _default_transport(method, url, headers, body_bytes):
    request = urllib.request.Request(
        url, data=body_bytes, headers=dict(headers or {}), method=method)
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return response.status, response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        try:
            text = exc.read().decode("utf-8", errors="replace")
        except Exception:
            text = ""
        return exc.code, text


class _Ctx:
    def __init__(self, tool_name, args, env, approve, transport):
        self.tool_name = tool_name
        self.args = args or {}
        self.env = env or {}
        self.approve = approve
        self.transport = transport or _default_transport
        self.secrets = _collect_secrets(self.env, self.args)

    def add_secret(self, value):
        if isinstance(value, str) and len(value) >= 4 and value not in self.secrets:
            self.secrets.insert(0, value)

    def arg(self, key, default=""):
        value = self.args.get(key, default)
        return value.strip() if isinstance(value, str) else value

    def limit(self, default=20, maximum=100):
        try:
            return max(1, min(maximum, int(self.args.get("limit", default))))
        except Exception:
            return default

    def request(self, method, url, headers=None, body=None, form=None, raw=None):
        """Transport call. body=dict/list -> JSON, form=dict -> urlencoded, raw=bytes/str."""
        final_headers = {"User-Agent": "BlancAgent"}
        final_headers.update(headers or {})
        body_bytes = None
        if raw is not None:
            body_bytes = raw if isinstance(raw, bytes) else str(raw).encode("utf-8")
        elif form is not None:
            body_bytes = urllib.parse.urlencode(form).encode("utf-8")
            final_headers.setdefault("Content-Type", "application/x-www-form-urlencoded")
        elif body is not None:
            body_bytes = json.dumps(body).encode("utf-8")
            final_headers.setdefault("Content-Type", "application/json")
        status, text = self.transport(method, url, final_headers, body_bytes)
        return int(status), text if isinstance(text, str) else str(text or "")


def _basic(ctx, username, password):
    encoded = base64.b64encode(f"{username}:{password}".encode("utf-8")).decode("ascii")
    ctx.add_secret(encoded)
    ctx.add_secret(password)
    return f"Basic {encoded}"


def _pretty(text, limit=6000):
    text = (text or "").strip()
    if not text:
        return "(empty response)"
    try:
        parsed = json.loads(text)
        text = json.dumps(parsed, indent=2, ensure_ascii=False)
    except Exception:
        pass
    if len(text) > limit:
        text = text[:limit] + "\n... (response was long and has been truncated)"
    return text


def _api_result(ctx, status, text, ok_prefix, fail_hint=""):
    if 200 <= status < 300:
        return f"{ok_prefix}\n{_pretty(text)}"
    hint = f" {fail_hint}" if fail_hint else ""
    return (f"The request failed (HTTP {status}).{hint}\n"
            f"Server response: {_pretty(text, 1500)}")


def _call(ctx, method, url, headers, ok_prefix, body=None, form=None, raw=None,
          fail_hint=""):
    status, text = ctx.request(method, url, headers, body=body, form=form, raw=raw)
    return _api_result(ctx, status, text, ok_prefix, fail_hint)


def _quote(value):
    return urllib.parse.quote(str(value), safe="")


def _missing_config(spec, env):
    groups = _ENV_REQUIREMENTS.get(spec["name"], [])
    missing = []
    for group in groups:
        if not _env(env, *group):
            missing.append(" or ".join(group))
    if not missing:
        return ""
    display = _DISPLAY.get(spec["connector_id"], spec["connector_id"])
    return (f"Connect {display} from the Connectors page first. "
            f"Missing: {', '.join(missing)}. "
            f"Add the key only on the Connectors page or in .env; never send it in chat.")


def _approval_action(ctx, spec):
    args = ctx.args
    bits = [spec["name"]]
    for key in ("to", "subject", "title", "summary", "content", "text",
                "name", "table", "project_key", "subreddit", "path"):
        value = args.get(key)
        if isinstance(value, str) and value.strip():
            bits.append(f"{key}: {value.strip()[:160]}")
            if len(bits) >= 3:
                break
    url = args.get("url")
    if isinstance(url, str) and url.strip():
        parsed = urllib.parse.urlparse(url.strip())
        # Never show the query - it may contain a token.
        bits.append(f"url host: {parsed.netloc or '(invalid url)'}")
    return " | ".join(bits)


def _is_approved(ctx, spec):
    approve = ctx.approve
    if approve is None:
        return False
    action = _scrub(_approval_action(ctx, spec), ctx.secrets)
    try:
        if callable(approve):
            return bool(approve(action))
        if hasattr(approve, "request"):
            return bool(approve.request(action))
        return approve is True
    except Exception:
        return False


# ------------------------------------------------------------------ generic / catalog


def _load_catalog():
    try:
        import blanc_catalog  # another module; use it if present, otherwise fall back
        return blanc_catalog
    except Exception:
        return None


def _catalog_call(func, candidates):
    """Call a catalog function with an unknown signature using named kwargs."""
    import inspect
    try:
        params = inspect.signature(func).parameters
    except Exception:
        return func()
    if any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()):
        return func(**candidates)
    kwargs = {k: v for k, v in candidates.items() if k in params}
    # A required positional missing from candidates -> give up; fallback runs.
    for name, param in params.items():
        if (param.default is inspect.Parameter.empty
                and param.kind in (param.POSITIONAL_ONLY, param.POSITIONAL_OR_KEYWORD)
                and name not in kwargs):
            raise TypeError(f"catalog function needs {name}, which we do not have")
    return func(**kwargs)


def _connector_configured(connector_id, env):
    """Fallback status: are any of this connector's tools' env requirements met?"""
    tools = [s for s in TOOL_SPECS if s["connector_id"] == connector_id]
    needs_key = [s for s in tools if _ENV_REQUIREMENTS.get(s["name"])]
    if not needs_key:
        return "no key required, ready"
    if any(not _missing_config(s, env) for s in needs_key):
        return "connected"
    return "not connected"


def _format_catalog_entries(entries):
    lines = ["Connectors (secrets are never shown):"]
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        cid = entry.get("id") or entry.get("connector_id") or "?"
        name = entry.get("name") or cid
        status = entry.get("status") or "?"
        category = entry.get("category") or ""
        lines.append(f"- {cid} | {name}" + (f" | {category}" if category else "")
                     + f" | status: {status}")
    return "\n".join(lines) if len(lines) > 1 else ""


def _custom_store_path(ctx):
    from pathlib import Path
    given = (ctx.args.get("store_path") or ctx.args.get("custom_store_path")
             or _env(ctx.env, "BLANC_CUSTOM_CONNECTORS_PATH"))
    if given:
        return str(given)
    return str(Path(__file__).resolve().parent / "custom_connectors.json")


def _h_connector_list(ctx):
    catalog = _load_catalog()
    if catalog is not None:
        for fname in ("list_connectors", "catalog_list", "get_catalog"):
            func = getattr(catalog, fname, None)
            if callable(func):
                try:
                    result = _catalog_call(func, {
                        "env": ctx.env,
                        "custom_store_path": _custom_store_path(ctx)})
                    if isinstance(result, list) and result:
                        formatted = _format_catalog_entries(result)
                        if formatted:
                            return formatted
                    if result:
                        return _pretty(result if isinstance(result, str)
                                       else json.dumps(result, ensure_ascii=False, default=str))
                except Exception:
                    break
        for attr in ("CATALOG", "CONNECTORS", "CONNECTOR_CATALOG"):
            data = getattr(catalog, attr, None)
            if isinstance(data, list) and data:
                formatted = _format_catalog_entries(data)
                if formatted:
                    return formatted
    lines = ["Connectors (extra platforms) - with status:"]
    for connector_id in CONNECTOR_IDS:
        tools = [s["name"] for s in TOOL_SPECS if s["connector_id"] == connector_id]
        lines.append(f"- {_DISPLAY.get(connector_id, connector_id)} [{connector_id}]: "
                     f"{_connector_configured(connector_id, ctx.env)} | tools: {', '.join(tools)}")
    lines.append("Gmail/GitHub/Calendar/Drive/Docs/X/Telegram/WhatsApp are in the original connectors and are not duplicated here.")
    return "\n".join(lines)


def _h_connector_status(ctx):
    wanted = str(ctx.arg("connector_id", "") or "").strip()
    catalog = _load_catalog()
    if catalog is not None and not wanted:
        func = getattr(catalog, "connector_status_summary", None)
        if callable(func):
            try:
                result = _catalog_call(func, {
                    "env": ctx.env,
                    "custom_store_path": _custom_store_path(ctx)})
                if isinstance(result, dict) and result.get("counts"):
                    counts = result["counts"]
                    ready = [str(c.get("name") or c.get("id"))
                             for c in result.get("connectors") or []
                             if isinstance(c, dict)
                             and c.get("status") in ("configured", "ready")]
                    text = (f"Connector status - {counts.get('total', '?')} in total, "
                            f"ready {counts.get('ready', 0)}, configured "
                            f"{counts.get('configured', 0)}, setup pending "
                            f"{counts.get('not_configured', 0)}")
                    if ready:
                        text += ". Active: " + ", ".join(ready)
                    return text
                if result:
                    return _pretty(result if isinstance(result, str)
                                   else json.dumps(result, ensure_ascii=False, default=str))
            except Exception:
                pass
    if catalog is not None and wanted:
        func = getattr(catalog, "get_catalog", None)
        if callable(func):
            try:
                entries = _catalog_call(func, {
                    "env": ctx.env,
                    "custom_store_path": _custom_store_path(ctx)})
                for entry in entries or []:
                    if isinstance(entry, dict) and str(
                            entry.get("id") or entry.get("connector_id")) == wanted:
                        line = _format_catalog_entries([entry]).split("\n", 1)[-1]
                        if entry.get("status") in ("", "not_configured", None):
                            line += ("\nThis is not connected yet - connect it from the "
                                     "Connectors page first; do not send the secret in chat.")
                        return line
            except Exception:
                pass
    ids = [wanted] if wanted else CONNECTOR_IDS
    lines = []
    for connector_id in ids:
        if connector_id not in CONNECTOR_IDS:
            lines.append(f"{connector_id}: this connector is not in the extra list.")
            continue
        lines.append(f"{_DISPLAY.get(connector_id, connector_id)} [{connector_id}]: "
                     f"{_connector_configured(connector_id, ctx.env)} (keys are never shown)")
    return "\n".join(lines)


def _h_connector_call(ctx):
    connector_id = str(ctx.arg("connector_id")).strip()
    action = str(ctx.arg("action")).strip()
    call_args = ctx.args.get("args") if isinstance(ctx.args.get("args"), dict) else {}
    catalog = _load_catalog()
    func = getattr(catalog, "call_custom_connector", None) if catalog else None
    if not callable(func):
        return ("Custom connectors are not available yet - the blanc_catalog module "
                "was not found, so I will not claim a fake success. Create a custom "
                "connector on the Connectors page first, then this will work.")
    # Approval was already obtained in execute_connector_tool (this is a
    # write tool), so the catalog is not asked for approval again.
    params = call_args.get("params", call_args)
    body = call_args.get("body", call_args)
    result = _catalog_call(func, {
        "store_path": _custom_store_path(ctx),
        "custom_store_path": _custom_store_path(ctx),
        "custom_id": connector_id,
        "connector_id": connector_id, "id": connector_id,
        "endpoint_name": action, "endpoint": action,
        "action": action, "tool_name": action, "tool": action, "method": action,
        "args": call_args, "arguments": call_args,
        "params": params if isinstance(params, dict) else call_args,
        "body": body, "payload": call_args, "env": ctx.env,
        "approve": lambda _action: True, "approval": lambda _action: True,
        "transport": ctx.transport,
    })
    if isinstance(result, dict) and result.get("ok") is False:
        return str(result.get("message") or result.get("error")
                   or "The custom connector call failed.")
    if isinstance(result, str):
        return result
    return _pretty(json.dumps(result, ensure_ascii=False, default=str))


# ------------------------------------------------------------------ outlook


def _outlook_user_pass(ctx):
    return (_env(ctx.env, "OUTLOOK_IMAP_USER", "OUTLOOK_EMAIL"),
            _env(ctx.env, "OUTLOOK_IMAP_PASSWORD", "OUTLOOK_PASSWORD"))


def _h_outlook_search(ctx):
    user, password = _outlook_user_pass(ctx)
    host = _env(ctx.env, "OUTLOOK_IMAP_HOST") or "outlook.office365.com"
    query = str(ctx.arg("query", "") or "").strip()
    limit = ctx.limit(5, 50)
    mail = None
    try:
        mail = imaplib.IMAP4_SSL(host)
        mail.login(user, password)
        mail.select("INBOX")
        if query:
            safe = query.replace("\\", "\\\\").replace('"', '\\"')
            criteria = f'(TEXT "{safe}")'
        else:
            criteria = "ALL"
        _typ, data = mail.search(None, criteria)
        ids = data[0].split() if data and data[0] else []
        ids = ids[-limit:][::-1]
        if not ids:
            return f"No mail found in Outlook for '{query}'."
        import email as email_lib
        lines = [f"{len(ids)} newest Outlook mail(s):"]
        for msg_id in ids:
            _typ, fetched = mail.fetch(
                msg_id, "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)])")
            header_bytes = b""
            for part in fetched or []:
                if isinstance(part, tuple) and len(part) > 1:
                    header_bytes = part[1]
                    break
            message = email_lib.message_from_bytes(header_bytes)
            lines.append(f"\nFrom: {message.get('From', '(unknown)')}"
                         f"\nSubject: {message.get('Subject', '(no subject)')}"
                         f"\nDate: {message.get('Date', '(unknown)')}")
        return "\n".join(lines)
    except Exception as exc:
        return (f"Could not read Outlook mail. Microsoft requires an app password "
                f"or OAuth on many accounts - the normal password may be disabled; check that. "
                f"(error: {_scrub(str(exc), ctx.secrets)})")
    finally:
        if mail is not None:
            try:
                mail.logout()
            except Exception:
                pass


def _h_outlook_send(ctx):
    user, password = _outlook_user_pass(ctx)
    host = _env(ctx.env, "OUTLOOK_SMTP_HOST") or "smtp.office365.com"
    try:
        port = int(_env(ctx.env, "OUTLOOK_SMTP_PORT") or 587)
    except Exception:
        port = 587
    to = str(ctx.arg("to")).strip()
    if "@" not in to:
        return "Please provide a valid email address - it is not clear who to send to."
    message = EmailMessage()
    message["From"] = user
    message["To"] = to
    message["Subject"] = str(ctx.arg("subject", "") or "")
    message.set_content(str(ctx.arg("body", "") or ""))
    server = None
    try:
        server = smtplib.SMTP(host, port, timeout=20)
        server.ehlo()
        server.starttls()
        server.ehlo()
        server.login(user, password)
        if hasattr(server, "send_message"):
            server.send_message(message)
        else:
            server.sendmail(user, [to], message.as_string())
        return f"Mail sent via Outlook: {to}"
    except Exception as exc:
        return (f"Could not send Outlook mail. This may be an app password/OAuth issue. "
                f"(error: {_scrub(str(exc), ctx.secrets)})")
    finally:
        if server is not None:
            try:
                server.quit()
            except Exception:
                pass


# ------------------------------------------------------------------ sheets / dropbox


def _h_sheets_read(ctx):
    sheet_id = _quote(ctx.arg("spreadsheet_id"))
    rng = _quote(ctx.arg("range", "A1:Z100") or "A1:Z100")
    token = _env(ctx.env, "GOOGLE_SHEETS_TOKEN")
    url = f"https://sheets.googleapis.com/v4/spreadsheets/{sheet_id}/values/{rng}"
    headers = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    else:
        api_key = _env(ctx.env, "GOOGLE_SHEETS_API_KEY")
        ctx.add_secret(api_key)
        url += f"?key={urllib.parse.quote(api_key)}"
    return _call(ctx, "GET", url, headers, "Sheet values:",
                 fail_hint="Check the sheet id, range, and token/API key (an API key can only read public sheets).")


def _h_sheets_append(ctx):
    sheet_id = _quote(ctx.arg("spreadsheet_id"))
    rng = _quote(ctx.arg("range", "A1") or "A1")
    values = ctx.args.get("values")
    if not values and ctx.args.get("row") is not None:
        values = [ctx.args["row"]]
    url = (f"https://sheets.googleapis.com/v4/spreadsheets/{sheet_id}/values/{rng}"
           f":append?valueInputOption=USER_ENTERED")
    headers = {"Authorization": f"Bearer {_env(ctx.env, 'GOOGLE_SHEETS_TOKEN')}"}
    return _call(ctx, "POST", url, headers, "Rows appended to the sheet:",
                 body={"values": values},
                 fail_hint="Check the token scope and edit access to the sheet.")


def _dropbox_headers(ctx):
    return {"Authorization": f"Bearer {_env(ctx.env, 'DROPBOX_TOKEN')}"}


def _h_dropbox_list(ctx):
    path = str(ctx.arg("path", "") or "").strip()
    if path and not path.startswith("/"):
        path = "/" + path
    # POST, but read-only (list_folder) - hence a read tool.
    return _call(ctx, "POST", "https://api.dropboxapi.com/2/files/list_folder",
                 _dropbox_headers(ctx), "Dropbox files:",
                 body={"path": path, "recursive": bool(ctx.args.get("recursive"))},
                 fail_hint="Check the token and path.")


def _h_dropbox_upload(ctx):
    path = str(ctx.arg("path")).strip()
    if not path.startswith("/"):
        path = "/" + path
    headers = _dropbox_headers(ctx)
    headers["Content-Type"] = "application/octet-stream"
    headers["Dropbox-API-Arg"] = json.dumps(
        {"path": path, "mode": "add", "autorename": True, "mute": False})
    return _call(ctx, "POST", "https://content.dropboxapi.com/2/files/upload",
                 headers, f"File uploaded to Dropbox: {path}",
                 raw=str(ctx.arg("text", "") or ""),
                 fail_hint="Check the token's files.content.write scope.")


# ------------------------------------------------------------------ gitlab / bitbucket


def _gitlab_base(ctx):
    return (_env(ctx.env, "GITLAB_BASE_URL") or "https://gitlab.com").rstrip("/")


def _h_gitlab_projects(ctx):
    headers = {"PRIVATE-TOKEN": _env(ctx.env, "GITLAB_TOKEN")}
    url = (f"{_gitlab_base(ctx)}/api/v4/projects?membership=true"
           f"&per_page={ctx.limit(20)}&order_by=last_activity_at")
    return _call(ctx, "GET", url, headers, "GitLab projects:",
                 fail_hint="Check the token.")


def _h_gitlab_issue(ctx):
    headers = {"PRIVATE-TOKEN": _env(ctx.env, "GITLAB_TOKEN")}
    project = _quote(ctx.arg("project_id"))
    body = {"title": str(ctx.arg("title"))}
    if ctx.arg("description"):
        body["description"] = str(ctx.arg("description"))
    return _call(ctx, "POST", f"{_gitlab_base(ctx)}/api/v4/projects/{project}/issues",
                 headers, "GitLab issue created:", body=body,
                 fail_hint="Check the project id and the token's api scope.")


def _h_bitbucket_repos(ctx):
    username = _env(ctx.env, "BITBUCKET_USERNAME")
    password = _env(ctx.env, "BITBUCKET_APP_PASSWORD")
    headers = {"Authorization": _basic(ctx, username, password)}
    workspace = str(ctx.arg("workspace", "") or _env(ctx.env, "BITBUCKET_WORKSPACE")).strip()
    if workspace:
        url = (f"https://api.bitbucket.org/2.0/repositories/{_quote(workspace)}"
               f"?pagelen={ctx.limit(20)}&sort=-updated_on")
    else:
        url = (f"https://api.bitbucket.org/2.0/repositories?role=member"
               f"&pagelen={ctx.limit(20)}&sort=-updated_on")
    return _call(ctx, "GET", url, headers, "Bitbucket repos:",
                 fail_hint="Check the username and app password (not the normal password).")


# ------------------------------------------------------------------ jira / linear


def _jira_headers(ctx):
    return {"Authorization": _basic(ctx, _env(ctx.env, "JIRA_EMAIL"),
                                     _env(ctx.env, "JIRA_API_TOKEN")),
            "Accept": "application/json"}


def _jira_base(ctx):
    return _env(ctx.env, "JIRA_BASE_URL").rstrip("/")


def _h_jira_search(ctx):
    # The new Jira Cloud search endpoint is POST, but read-only.
    body = {"jql": str(ctx.arg("jql")), "maxResults": ctx.limit(20),
            "fields": ["summary", "status", "assignee", "updated"]}
    return _call(ctx, "POST", f"{_jira_base(ctx)}/rest/api/3/search/jql",
                 _jira_headers(ctx), "Jira issues:", body=body,
                 fail_hint="Check the JQL, base URL, and API token.")


def _h_jira_issue(ctx):
    fields = {
        "project": {"key": str(ctx.arg("project_key")).strip()},
        "summary": str(ctx.arg("summary")),
        "issuetype": {"name": str(ctx.arg("issue_type", "Task") or "Task")},
    }
    description = str(ctx.arg("description", "") or "")
    if description:
        fields["description"] = {
            "type": "doc", "version": 1,
            "content": [{"type": "paragraph",
                         "content": [{"type": "text", "text": description}]}],
        }
    return _call(ctx, "POST", f"{_jira_base(ctx)}/rest/api/3/issue",
                 _jira_headers(ctx), "Jira issue created:",
                 body={"fields": fields},
                 fail_hint="Check the project key and issue type.")


def _linear_headers(ctx):
    # The personal API key goes directly in Authorization; no Bearer prefix.
    return {"Authorization": _env(ctx.env, "LINEAR_API_KEY")}


def _h_linear_issues(ctx):
    query = ("query($first:Int!){ issues(first:$first){ nodes{ id identifier "
             "title url state{name} assignee{name} } } }")
    return _call(ctx, "POST", "https://api.linear.app/graphql", _linear_headers(ctx),
                 "Linear issues:",
                 body={"query": query, "variables": {"first": ctx.limit(20)}},
                 fail_hint="Check the API key.")


def _h_linear_issue(ctx):
    mutation = ("mutation($input:IssueCreateInput!){ issueCreate(input:$input){ "
                "success issue{ id identifier title url } } }")
    issue_input = {"teamId": str(ctx.arg("team_id")).strip(),
                   "title": str(ctx.arg("title"))}
    if ctx.arg("description"):
        issue_input["description"] = str(ctx.arg("description"))
    return _call(ctx, "POST", "https://api.linear.app/graphql", _linear_headers(ctx),
                 "Linear issue created:",
                 body={"query": mutation, "variables": {"input": issue_input}},
                 fail_hint="Check the team id.")


# ------------------------------------------------------------------ discord / slack


def _h_discord_webhook(ctx):
    body = {"content": str(ctx.arg("content"))[:2000]}
    if ctx.arg("username"):
        body["username"] = str(ctx.arg("username"))
    return _call(ctx, "POST", _env(ctx.env, "DISCORD_WEBHOOK_URL"), {},
                 "Message sent to Discord:", body=body,
                 fail_hint="Check the webhook URL (created in channel settings).")


def _h_discord_messages(ctx):
    headers = {"Authorization": f"Bot {_env(ctx.env, 'DISCORD_BOT_TOKEN')}"}
    url = (f"https://discord.com/api/v10/channels/{_quote(ctx.arg('channel_id'))}"
           f"/messages?limit={ctx.limit(20)}")
    return _call(ctx, "GET", url, headers, "Discord messages:",
                 fail_hint="Check that the bot is in that server/channel and has permission to read it.")


def _h_slack_webhook(ctx):
    return _call(ctx, "POST", _env(ctx.env, "SLACK_WEBHOOK_URL"), {},
                 "Message sent to Slack:",
                 body={"text": str(ctx.arg("text"))},
                 fail_hint="Check the webhook URL.")


def _h_slack_channels(ctx):
    headers = {"Authorization": f"Bearer {_env(ctx.env, 'SLACK_BOT_TOKEN')}"}
    url = f"https://slack.com/api/conversations.list?limit={ctx.limit(100)}"
    return _call(ctx, "GET", url, headers, "Slack channels:",
                 fail_hint="Check the bot token and channels:read scope.")


# ------------------------------------------------------------------ reddit / spotify (OAuth token flow)


def _oauth_token(ctx, url, basic_user, basic_pass, form, extra_headers=None):
    """Fetch a token; it goes into ctx.secrets so it never appears in output.
    Returns (token, error_text) - exactly one of the two is empty."""
    headers = {"Authorization": _basic(ctx, basic_user, basic_pass)}
    headers.update(extra_headers or {})
    status, text = ctx.request("POST", url, headers, form=form)
    if not (200 <= status < 300):
        return "", _api_result(ctx, status, text, "",
                               "Check the client id/secret.")
    try:
        token = json.loads(text).get("access_token", "")
    except Exception:
        token = ""
    if not token:
        return "", "No token received - check the app type and keys."
    ctx.add_secret(token)
    return token, ""


def _reddit_ua(ctx):
    return _env(ctx.env, "REDDIT_USER_AGENT") or "BlancAgent/1.0 (personal agent)"


def _h_reddit_search(ctx):
    token, error = _oauth_token(
        ctx, "https://www.reddit.com/api/v1/access_token",
        _env(ctx.env, "REDDIT_CLIENT_ID"), _env(ctx.env, "REDDIT_CLIENT_SECRET"),
        {"grant_type": "client_credentials"},
        {"User-Agent": _reddit_ua(ctx)})
    if error:
        return f"Could not get a Reddit token.\n{error}"
    query = urllib.parse.urlencode(
        {"q": str(ctx.arg("query")), "limit": ctx.limit(10), "sort": "relevance"})
    subreddit = str(ctx.arg("subreddit", "") or "").strip().strip("/")
    base = (f"https://oauth.reddit.com/r/{_quote(subreddit)}/search?restrict_sr=1&"
            if subreddit else "https://oauth.reddit.com/search?")
    headers = {"Authorization": f"Bearer {token}", "User-Agent": _reddit_ua(ctx)}
    return _call(ctx, "GET", base + query, headers, "Reddit search results:",
                 fail_hint="Check the app type (script/web) and keys.")


def _h_reddit_post(ctx):
    # Approval already happened in execute_connector_tool - the token
    # fetch also happens only after approval; no transport call without it.
    token, error = _oauth_token(
        ctx, "https://www.reddit.com/api/v1/access_token",
        _env(ctx.env, "REDDIT_CLIENT_ID"), _env(ctx.env, "REDDIT_CLIENT_SECRET"),
        {"grant_type": "password",
         "username": _env(ctx.env, "REDDIT_USERNAME"),
         "password": _env(ctx.env, "REDDIT_PASSWORD")},
        {"User-Agent": _reddit_ua(ctx)})
    if error:
        return ("The Reddit post failed - the password grant failed. This requires a "
                "script-type Reddit app and the correct username/password, and if the account "
                f"has 2FA enabled, this route may be blocked.\n{error}")
    form = {"sr": str(ctx.arg("subreddit")).strip().strip("/").removeprefix("r/"),
            "kind": "self", "title": str(ctx.arg("title")),
            "text": str(ctx.arg("text", "") or ""), "api_type": "json"}
    headers = {"Authorization": f"Bearer {token}", "User-Agent": _reddit_ua(ctx)}
    return _call(ctx, "POST", "https://oauth.reddit.com/api/submit", headers,
                 "Reddit post submitted:", form=form,
                 fail_hint="Check the subreddit rules and karma requirement.")


def _h_spotify_search(ctx):
    token, error = _oauth_token(
        ctx, "https://accounts.spotify.com/api/token",
        _env(ctx.env, "SPOTIFY_CLIENT_ID"), _env(ctx.env, "SPOTIFY_CLIENT_SECRET"),
        {"grant_type": "client_credentials"})
    if error:
        return f"Could not get a Spotify token.\n{error}"
    search_type = str(ctx.arg("type", "track") or "track").strip()
    if search_type not in ("track", "artist", "album", "playlist"):
        search_type = "track"
    query = urllib.parse.urlencode(
        {"q": str(ctx.arg("query")), "type": search_type, "limit": ctx.limit(10, 50)})
    headers = {"Authorization": f"Bearer {token}"}
    return _call(ctx, "GET", f"https://api.spotify.com/v1/search?{query}", headers,
                 "Spotify results:", fail_hint="Check the client id/secret.")


# ------------------------------------------------------------------ youtube


def _youtube_url(ctx, path, params):
    api_key = _env(ctx.env, "YOUTUBE_API_KEY")
    ctx.add_secret(api_key)
    params = dict(params)
    params["key"] = api_key
    return f"https://www.googleapis.com/youtube/v3/{path}?" + urllib.parse.urlencode(params)


def _h_youtube_search(ctx):
    url = _youtube_url(ctx, "search", {
        "part": "snippet", "type": "video", "q": str(ctx.arg("query")),
        "maxResults": ctx.limit(10, 50)})
    return _call(ctx, "GET", url, {}, "YouTube results:",
                 fail_hint="Check the API key and whether YouTube Data API v3 is enabled.")


def _h_youtube_channel(ctx):
    params = {"part": "snippet,statistics"}
    if ctx.arg("channel_id"):
        params["id"] = str(ctx.arg("channel_id")).strip()
    else:
        handle = str(ctx.arg("handle")).strip()
        params["forHandle"] = handle if handle.startswith("@") else "@" + handle
    return _call(ctx, "GET", _youtube_url(ctx, "channels", params), {},
                 "YouTube channel:", fail_hint="Check the channel id/handle.")


# ------------------------------------------------------------------ notion / trello / todoist


def _notion_headers(ctx):
    return {"Authorization": f"Bearer {_env(ctx.env, 'NOTION_TOKEN')}",
            "Notion-Version": "2022-06-28"}


def _h_notion_search(ctx):
    body = {"page_size": ctx.limit(10)}
    if ctx.arg("query"):
        body["query"] = str(ctx.arg("query"))
    return _call(ctx, "POST", "https://api.notion.com/v1/search", _notion_headers(ctx),
                 "Notion results:", body=body,
                 fail_hint="Check whether the page is shared with the integration.")


def _h_notion_page(ctx):
    title = str(ctx.arg("title"))
    if ctx.arg("database_id"):
        prop = str(ctx.arg("title_property", "Name") or "Name")
        body = {
            "parent": {"database_id": str(ctx.arg("database_id")).strip()},
            "properties": {prop: {"title": [{"text": {"content": title}}]}},
        }
    else:
        body = {
            "parent": {"page_id": str(ctx.arg("parent_page_id")).strip()},
            "properties": {"title": [{"text": {"content": title}}]},
        }
    if ctx.arg("text"):
        body["children"] = [{
            "object": "block", "type": "paragraph",
            "paragraph": {"rich_text": [{"type": "text",
                                         "text": {"content": str(ctx.arg("text"))}}]},
        }]
    return _call(ctx, "POST", "https://api.notion.com/v1/pages", _notion_headers(ctx),
                 "Notion page created:", body=body,
                 fail_hint="Check whether the parent page/database is shared with the integration.")


def _trello_auth_query(ctx):
    api_key = _env(ctx.env, "TRELLO_API_KEY")
    token = _env(ctx.env, "TRELLO_TOKEN")
    ctx.add_secret(api_key)
    ctx.add_secret(token)
    return urllib.parse.urlencode({"key": api_key, "token": token})


def _h_trello_boards(ctx):
    url = (f"https://api.trello.com/1/members/me/boards?"
           f"{_trello_auth_query(ctx)}&fields=name,url")
    return _call(ctx, "GET", url, {}, "Trello boards:",
                 fail_hint="Check the API key and token.")


def _h_trello_card(ctx):
    body = {"idList": str(ctx.arg("list_id")).strip(), "name": str(ctx.arg("name"))}
    if ctx.arg("description"):
        body["desc"] = str(ctx.arg("description"))
    return _call(ctx, "POST", f"https://api.trello.com/1/cards?{_trello_auth_query(ctx)}",
                 {}, "Trello card created:", body=body,
                 fail_hint="Check the list id.")


def _todoist_headers(ctx):
    return {"Authorization": f"Bearer {_env(ctx.env, 'TODOIST_TOKEN')}"}


def _h_todoist_tasks(ctx):
    url = "https://api.todoist.com/rest/v2/tasks"
    if ctx.arg("project_id"):
        url += "?project_id=" + _quote(ctx.arg("project_id"))
    return _call(ctx, "GET", url, _todoist_headers(ctx), "Todoist tasks:",
                 fail_hint="Check the token.")


def _h_todoist_add(ctx):
    body = {"content": str(ctx.arg("content"))}
    for key in ("description", "due_string", "project_id"):
        if ctx.arg(key):
            body[key] = str(ctx.arg(key))
    return _call(ctx, "POST", "https://api.todoist.com/rest/v2/tasks",
                 _todoist_headers(ctx), "Todoist task added:", body=body,
                 fail_hint="Check the token.")


# ------------------------------------------------------------------ airtable / supabase


def _airtable_url(ctx):
    return (f"https://api.airtable.com/v0/{_quote(ctx.arg('base_id'))}"
            f"/{_quote(ctx.arg('table'))}")


def _h_airtable_list(ctx):
    headers = {"Authorization": f"Bearer {_env(ctx.env, 'AIRTABLE_TOKEN')}"}
    url = f"{_airtable_url(ctx)}?maxRecords={ctx.limit(20)}"
    return _call(ctx, "GET", url, headers, "Airtable records:",
                 fail_hint="Check the base id, table name, and token scope.")


def _h_airtable_create(ctx):
    headers = {"Authorization": f"Bearer {_env(ctx.env, 'AIRTABLE_TOKEN')}"}
    fields = ctx.args.get("fields") if isinstance(ctx.args.get("fields"), dict) else {}
    return _call(ctx, "POST", _airtable_url(ctx), headers,
                 "Airtable record created:",
                 body={"records": [{"fields": fields}]},
                 fail_hint="Column names must match the table exactly.")


def _supabase_headers(ctx, extra=None):
    key = _env(ctx.env, "SUPABASE_KEY")
    headers = {"apikey": key, "Authorization": f"Bearer {key}"}
    headers.update(extra or {})
    return headers


def _supabase_table_url(ctx):
    base = _env(ctx.env, "SUPABASE_URL").rstrip("/")
    return f"{base}/rest/v1/{_quote(ctx.arg('table'))}"


def _h_supabase_select(ctx):
    params = {"select": str(ctx.arg("select", "*") or "*"),
              "limit": str(ctx.limit(20, 1000))}
    url = _supabase_table_url(ctx) + "?" + urllib.parse.urlencode(params)
    filter_value = str(ctx.arg("filter", "") or "").strip()
    if filter_value:
        url += "&" + filter_value
    return _call(ctx, "GET", url, _supabase_headers(ctx), "Supabase rows:",
                 fail_hint="Check the table name, key, and RLS policy.")


def _h_supabase_insert(ctx):
    record = ctx.args.get("record") if isinstance(ctx.args.get("record"), dict) else {}
    headers = _supabase_headers(ctx, {"Prefer": "return=representation"})
    return _call(ctx, "POST", _supabase_table_url(ctx), headers,
                 "Row inserted into Supabase:", body=record,
                 fail_hint="Check the column names and RLS policy.")


# ------------------------------------------------------------------ hackerone / bugcrowd / guides


def _hackerone_headers(ctx):
    return {"Authorization": _basic(ctx, _env(ctx.env, "HACKERONE_USERNAME"),
                                     _env(ctx.env, "HACKERONE_TOKEN")),
            "Accept": "application/json"}


def _h_hackerone_programs(ctx):
    url = (f"https://api.hackerone.com/v1/hackers/programs"
           f"?page[size]={ctx.limit(25)}")
    return _call(ctx, "GET", url, _hackerone_headers(ctx), "HackerOne programs:",
                 fail_hint="Check the username and API token.")


def _h_hackerone_reports(ctx):
    url = (f"https://api.hackerone.com/v1/hackers/me/reports"
           f"?page[size]={ctx.limit(25)}")
    return _call(ctx, "GET", url, _hackerone_headers(ctx), "HackerOne reports:",
                 fail_hint="Check the username and API token.")


def _h_bugcrowd_status(ctx):
    token = _env(ctx.env, "BUGCROWD_TOKEN", "BUGCROWD_API_TOKEN")
    guide = (
        "The honest picture on Bugcrowd: the public API for researchers is very limited - "
        "submission status is usually only visible on the website; there is no reliable "
        "public API I can fetch the status from.\n"
        "Guided steps:\n"
        "1. Log in at bugcrowd.com.\n"
        "2. Check the report status in your profile/submissions section "
        "(triaged, rewarded, or duplicate will show there).\n"
        "3. Record the status you see in Blanc's bug bounty tracker, so the "
        "held/sent/rewarded counts stay accurate.\n"
        "I will not claim a fake API success - what the website shows is the truth.")
    if not token:
        return guide
    ctx.add_secret(token)
    headers = {"Authorization": f"Token {token}", "Accept": "application/json"}
    status, text = ctx.request("GET", "https://api.bugcrowd.com/submissions", headers)
    if 200 <= status < 300:
        return ("Response received from the Bugcrowd API (note: this endpoint depends on "
                f"the account type; cross-check on the website):\n{_pretty(text)}")
    return (f"Tried the Bugcrowd API but it did not work (HTTP {status}) - "
            f"this is common because the researcher public API is limited.\n{guide}")


def _h_patchstack_guide(ctx):
    plugin = str(ctx.arg("plugin", "") or "").strip()
    vuln_type = str(ctx.arg("vuln_type", "") or "").strip()
    subject = f" ({plugin}{', ' + vuln_type if vuln_type else ''})" if plugin else ""
    return (
        f"Patchstack submission guide{subject}:\n"
        "First, the truth: there is no public API for submitting a report to Patchstack that "
        "Blanc can run - the actual submission must be done by you on the Patchstack website. "
        "I will never falsely claim it was submitted.\n"
        "Steps:\n"
        "1. Duplicate check first: search the plugin name in the Patchstack vulnerability database - "
        "if the same bug is already listed, do not send a new report.\n"
        "2. Log in to Patchstack with your researcher account and open the vulnerability "
        "submission form (for WordPress plugins/themes).\n"
        "3. In the form, clearly state: plugin slug, affected version, vulnerability type, "
        "proof-of-concept steps, and impact. Demonstrate the PoC on your own local/test site; "
        "never run a harmful test on a real site.\n"
        "4. After submitting, add the reference/status you receive to Blanc's bug bounty "
        "tracker: platform=Patchstack, plugin, type, date, status=submitted.\n"
        "5. Send one bug to one platform only (choose the best profit/goodwill option), and "
        "do not forget to mail the vendor after the platform submission.\n"
        "6. When Patchstack replies, update the tracker status - valid/rewarded/"
        "duplicate, whatever it is, record exactly that.")


def _h_wordfence_guide(ctx):
    plugin = str(ctx.arg("plugin", "") or "").strip()
    vuln_type = str(ctx.arg("vuln_type", "") or "").strip()
    subject = f" ({plugin}{', ' + vuln_type if vuln_type else ''})" if plugin else ""
    return (
        f"Wordfence report guide{subject}:\n"
        "First, the truth: there is no public API for reporting a vulnerability to Wordfence "
        "that Blanc can run - the actual report goes through Wordfence's official disclosure route, "
        "which is given on their website (the route can change, so "
        "confirm the current page on the website). I will never falsely claim "
        "the report was sent.\n"
        "Steps:\n"
        "1. Duplicate check first: search the plugin in the Wordfence Intelligence vulnerability "
        "database - if it is already listed, do not send it again.\n"
        "2. Open the official vulnerability disclosure/submission page on the Wordfence "
        "website and use the form/route given there.\n"
        "3. In the report, clearly state: plugin slug, affected version, vulnerability type, "
        "proof-of-concept steps, and impact. PoC only on your own local/test setup; "
        "never run a harmful test on a real site.\n"
        "4. After sending, add an entry to Blanc's bug bounty tracker: "
        "platform=Wordfence, plugin, type, date, status=submitted.\n"
        "5. One bug on one platform only (Patchstack or Wordfence, not both), and "
        "mail the vendor afterwards as well.\n"
        "6. When a reply arrives, update the tracker status - record the truth.")


# ------------------------------------------------------------------ webhook / rss / weather / crypto


def _h_webhook_send(ctx):
    url = str(ctx.arg("url")).strip()
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return "The webhook URL is not valid - it must start with https://."
    headers = {}
    extra = ctx.args.get("headers")
    if isinstance(extra, dict):
        for key, value in extra.items():
            headers[str(key)] = str(value)
    if isinstance(ctx.args.get("payload"), (dict, list)):
        return _call(ctx, "POST", url, headers,
                     f"Webhook sent ({parsed.netloc}):",
                     body=ctx.args["payload"], fail_hint="Check the URL and payload.")
    headers.setdefault("Content-Type", "text/plain; charset=utf-8")
    return _call(ctx, "POST", url, headers,
                 f"Webhook sent ({parsed.netloc}):",
                 raw=str(ctx.arg("text", "") or ""), fail_hint="Check the URL.")


def _local_name(tag):
    return tag.rsplit("}", 1)[-1].lower() if isinstance(tag, str) else ""


def _child_text(element, names):
    for child in element:
        if _local_name(child.tag) in names:
            if _local_name(child.tag) == "link" and child.get("href"):
                return child.get("href").strip()
            if child.text and child.text.strip():
                return child.text.strip()
    return ""


def parse_rss(text, limit=10):
    """Parse both RSS 2.0 and Atom. Returns [{title, link, date}, ...]."""
    root = ET.fromstring(text)
    items = []
    for element in root.iter():
        if _local_name(element.tag) in ("item", "entry"):
            title = _child_text(element, ("title",))
            link = _child_text(element, ("link",))
            date = _child_text(element, ("pubdate", "published", "updated", "date"))
            if title or link:
                items.append({"title": title or "(no title)",
                              "link": link, "date": date})
            if len(items) >= limit:
                break
    return items


def _h_rss_read(ctx):
    url = str(ctx.arg("url")).strip()
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return "The feed URL is not valid - it must start with https://."
    status, text = ctx.request("GET", url, {"Accept": "application/rss+xml, application/atom+xml, text/xml"})
    if not (200 <= status < 300):
        return _api_result(ctx, status, text, "", "Check the feed URL.")
    try:
        items = parse_rss(text, ctx.limit(10, 50))
    except Exception:
        return "The feed could not be parsed - it does not look like RSS/Atom XML. Check the URL."
    if not items:
        return "No items found in the feed."
    lines = [f"Latest {len(items)} feed items:"]
    for item in items:
        lines.append(f"- {item['title']}" + (f" ({item['date']})" if item["date"] else "")
                     + (f"\n  {item['link']}" if item["link"] else ""))
    return "\n".join(lines)


_BAREILLY_LAT, _BAREILLY_LON = 28.367, 79.4304


def _h_weather_now(ctx):
    used_default = ctx.args.get("latitude") is None or ctx.args.get("longitude") is None
    try:
        latitude = float(ctx.args.get("latitude", _BAREILLY_LAT))
        longitude = float(ctx.args.get("longitude", _BAREILLY_LON))
    except Exception:
        return "Provide latitude/longitude as numbers."
    if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
        return "Latitude must be between -90 and 90, and longitude between -180 and 180."
    timezone = str(ctx.arg("timezone", "Asia/Kolkata") or "Asia/Kolkata")
    query = urllib.parse.urlencode({
        "latitude": latitude, "longitude": longitude,
        "current": ("temperature_2m,relative_humidity_2m,apparent_temperature,"
                    "weather_code,wind_speed_10m"),
        "timezone": timezone,
    })
    url = f"https://api.open-meteo.com/v1/forecast?{query}"
    status, text = ctx.request("GET", url, {})
    if not (200 <= status < 300):
        return _api_result(ctx, status, text, "", "Check the coordinates.")
    place = ("approximate coordinates of Bareilly, UP (default - not your actual location)"
             if used_default else f"coordinates {latitude}, {longitude}")
    try:
        current = json.loads(text).get("current") or {}
    except Exception:
        current = {}
    if current:
        return (f"Current weather ({place}):\n"
                f"- Temperature: {current.get('temperature_2m', '?')}°C "
                f"(feels like: {current.get('apparent_temperature', '?')}°C)\n"
                f"- Humidity: {current.get('relative_humidity_2m', '?')}%\n"
                f"- Wind: {current.get('wind_speed_10m', '?')} km/h\n"
                f"- Time: {current.get('time', '?')} ({timezone})")
    return f"Weather response ({place}):\n{_pretty(text)}"


def _h_crypto_price(ctx):
    pair = str(ctx.arg("pair", "XBTUSD") or "XBTUSD").strip().upper().replace("/", "")
    aliases = {"BTC": "XBTUSD", "XBT": "XBTUSD", "ETH": "ETHUSD", "SOL": "SOLUSD",
               "XRP": "XRPUSD", "DOGE": "DOGEUSD", "ADA": "ADAUSD"}
    pair = aliases.get(pair, pair)
    url = "https://api.kraken.com/0/public/Ticker?" + urllib.parse.urlencode({"pair": pair})
    status, text = ctx.request("GET", url, {})
    label = ("This is for paper trading / analysis only - Blanc never does "
             "real trading.")
    if not (200 <= status < 300):
        return _api_result(ctx, status, text, "", "Check the pair name, e.g. XBTUSD.")
    try:
        data = json.loads(text)
        result = data.get("result") or {}
        errors = data.get("error") or []
    except Exception:
        data, result, errors = {}, {}, []
    if errors:
        return f"Kraken rejected the request: {errors}. Check the pair name (XBTUSD, ETHUSD...).\n{label}"
    lines = [f"Kraken public price ({pair}):"]
    for name, info in result.items():
        if isinstance(info, dict):
            last = (info.get("c") or ["?"])[0]
            high = (info.get("h") or ["?"])[-1]
            low = (info.get("l") or ["?"])[-1]
            lines.append(f"- {name}: last {last} | 24h high {high} | 24h low {low}")
    if len(lines) == 1:
        lines.append(_pretty(text))
    lines.append(label)
    return "\n".join(lines)


_HANDLERS = {
    "connector_list": _h_connector_list,
    "connector_status": _h_connector_status,
    "connector_call": _h_connector_call,
    "outlook_mail_search": _h_outlook_search,
    "outlook_mail_send": _h_outlook_send,
    "sheets_read": _h_sheets_read,
    "sheets_append": _h_sheets_append,
    "dropbox_list": _h_dropbox_list,
    "dropbox_upload_text": _h_dropbox_upload,
    "gitlab_projects": _h_gitlab_projects,
    "gitlab_create_issue": _h_gitlab_issue,
    "bitbucket_repos": _h_bitbucket_repos,
    "jira_search": _h_jira_search,
    "jira_create_issue": _h_jira_issue,
    "linear_issues": _h_linear_issues,
    "linear_create_issue": _h_linear_issue,
    "discord_send_webhook": _h_discord_webhook,
    "discord_channel_messages": _h_discord_messages,
    "slack_send_webhook": _h_slack_webhook,
    "slack_channels": _h_slack_channels,
    "reddit_search": _h_reddit_search,
    "reddit_post": _h_reddit_post,
    "youtube_search": _h_youtube_search,
    "youtube_channel": _h_youtube_channel,
    "spotify_search": _h_spotify_search,
    "notion_search": _h_notion_search,
    "notion_create_page": _h_notion_page,
    "trello_boards": _h_trello_boards,
    "trello_create_card": _h_trello_card,
    "todoist_tasks": _h_todoist_tasks,
    "todoist_add_task": _h_todoist_add,
    "airtable_list_records": _h_airtable_list,
    "airtable_create_record": _h_airtable_create,
    "supabase_select": _h_supabase_select,
    "supabase_insert": _h_supabase_insert,
    "hackerone_programs": _h_hackerone_programs,
    "hackerone_reports": _h_hackerone_reports,
    "bugcrowd_status": _h_bugcrowd_status,
    "patchstack_guide": _h_patchstack_guide,
    "wordfence_guide": _h_wordfence_guide,
    "webhook_send": _h_webhook_send,
    "rss_read": _h_rss_read,
    "weather_now": _h_weather_now,
    "crypto_price": _h_crypto_price,
}


# ------------------------------------------------------------------ public API

# Connectors page (catalog) env names -> this module's env names. Both
# names work, so a key entered on the page runs the tool.
_ENV_ALIASES = {
    "OUTLOOK_IMAP_USER": "OUTLOOK_ADDRESS",
    "OUTLOOK_IMAP_PASSWORD": "OUTLOOK_APP_PASSWORD",
    "DROPBOX_TOKEN": "DROPBOX_ACCESS_TOKEN",
    "TODOIST_TOKEN": "TODOIST_API_TOKEN",
    "SUPABASE_KEY": "SUPABASE_ANON_KEY",
    "HACKERONE_TOKEN": "HACKERONE_API_TOKEN",
    "BUGCROWD_TOKEN": "BUGCROWD_API_TOKEN",
    "GOOGLE_SHEETS_TOKEN": "GOOGLE_OAUTH_TOKEN",
    "DISCORD_WEBHOOK_URL": "DISCORD_WEBHOOK",
    "SLACK_WEBHOOK_URL": "SLACK_WEBHOOK",
}


def _normalize_env(env):
    normalized = dict(env or {})
    for canonical, alias in _ENV_ALIASES.items():
        if not str(normalized.get(canonical, "") or "").strip() and str(
                normalized.get(alias, "") or "").strip():
            normalized[canonical] = normalized[alias]
    return normalized


def execute_connector_tool(tool_name, args, env, approve=None, transport=None):
    """Run one extra connector tool. Always returns str, never raises.

    Write tools: without approve(action_str) returning True, a blocked
    message is returned with no transport call. Missing config: a
    Connectors-page message. Secrets never appear in output (scrubbed).
    """
    args = args if isinstance(args, dict) else {}
    env = _normalize_env(env if isinstance(env, dict) else {})
    spec = _SPEC_BY_NAME.get(str(tool_name or "").strip())
    ctx = _Ctx(str(tool_name or ""), args, env, approve, transport)
    try:
        if spec is None:
            return _scrub(
                f"Unknown tool: {tool_name}. Use connector_list to see all "
                f"tools.", ctx.secrets)

        missing = _missing_config(spec, env)
        if missing:
            # Be explicit and honest about Reddit posting.
            if spec["name"] == "reddit_post":
                missing += (" Reddit posting also requires a script-type app with "
                            "REDDIT_USERNAME/REDDIT_PASSWORD in env.")
            return _scrub(missing, ctx.secrets)

        required = spec["parameters"].get("required") or []
        absent = [key for key in required
                  if args.get(key) is None
                  or (isinstance(args.get(key), str) and not args[key].strip())]
        for group in _ARG_ALTERNATIVES.get(spec["name"], []):
            if not any(args.get(key) not in (None, "", [], {}) for key in group):
                absent.append(" or ".join(group))
        if absent:
            return _scrub(
                f"This information is required: {', '.join(absent)}. "
                f"Without it, {spec['name']} cannot run.", ctx.secrets)

        if spec["write"] and not _is_approved(ctx, spec):
            return _scrub(
                f"Stopped - {spec['name']} is a write/send action and "
                f"approval was not granted, so nothing was sent or done. "
                f"I will proceed only with approval.", ctx.secrets)

        handler = _HANDLERS.get(spec["name"])
        if handler is None:  # spec without a handler - no fake success
            return f"{spec['name']} is not implemented yet."
        result = handler(ctx)
        return _scrub(result, ctx.secrets)
    except Exception as exc:
        return _scrub(
            f"The task failed ({tool_name}). Check your internet connection and config. "
            f"(error: {exc})", ctx.secrets)
