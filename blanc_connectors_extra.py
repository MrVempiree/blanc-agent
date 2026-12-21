"""Blanc extra connectors - naye platforms (Outlook, Sheets, Dropbox, GitLab, ...).

Stdlib only, Windows 8GB laptop ke liye halka. Niyam:
- Saari keys sirf env dict se aati hain, kabhi hardcode nahi, kabhi output/log
  me nahi (echo ho jaye to scrub ho jati hain).
- Write/send/post/delete wale har tool se pehle approval gate: approve(action)
  True na mile to transport call hi nahi hota.
- Read wale tools bina approval chalte hain. Kuch read API POST use karti hain
  (Dropbox list_folder, Notion search, Linear GraphQL, Jira JQL search) - ye
  sirf padhti hain, isliye read mani gayi hain, description me likha hai.
- Config missing ho to crash nahi: "pehle Connectors page se ... connect karo".
- Koi trading connector nahi hai. crypto_price sirf Kraken public ticker hai,
  paper trading / analysis ke liye.
- Patchstack/Wordfence/Bugcrowd ke liye jhoothi API nahi hai - guided steps
  milte hain, submission asal website se hota hai.

Public API:
    TOOL_SPECS: list of {name, connector_id, description, parameters, write}
    execute_connector_tool(tool_name, args, env, approve=None, transport=None) -> str
        transport(method, url, headers, body_bytes) -> (status, text)
        approve(action_str) -> bool  (write tools ke liye zaroori)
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
          "Saare connectors ki list dikhao - kaun se platform jud sakte hain aur kaun se tools hain. Sirf padhna hai.",
          _params({}), False),
    _spec("connector_status", "generic",
          "Connectors ka status dekho - kaun connect hai, kaun nahi (keys kabhi nahi dikhti). connector_id do to sirf usi ka status.",
          _params({"connector_id": _p("string", "Optional: ek connector ka id, jaise gitlab")}), False),
    _spec("connector_call", "generic",
          "Custom connector ko call karo (jo catalog me add kiya gaya ho). Ye kuch bhi kar sakta hai isliye approval lagega.",
          _params({
              "connector_id": _p("string", "Custom connector ka id"),
              "action": _p("string", "Custom connector ka action/tool naam"),
              "args": _p("object", "Action ke arguments"),
          }, ["connector_id", "action"]), True),
    # ---- outlook ----
    _spec("outlook_mail_search", "outlook_imap",
          "Outlook mail IMAP se search karo (subject/text). Env: OUTLOOK_IMAP_USER, OUTLOOK_IMAP_PASSWORD, "
          "OUTLOOK_IMAP_HOST optional (default outlook.office365.com). Dhyan: Microsoft kai accounts par "
          "app password ya OAuth mangta hai, normal password band ho sakta hai.",
          _params({
              "query": _p("string", "Search shabd, khaali rakho to sabse naye mail"),
              "limit": _p("integer", "Kitne mail, default 5"),
          }), False),
    _spec("outlook_mail_send", "outlook_imap",
          "Outlook se SMTP mail bhejo. Approval lagega. Env: OUTLOOK_IMAP_USER, OUTLOOK_IMAP_PASSWORD, "
          "OUTLOOK_SMTP_HOST optional (default smtp.office365.com).",
          _params({
              "to": _p("string", "Kisko bhejna hai (email)"),
              "subject": _p("string", "Subject"),
              "body": _p("string", "Mail ka text"),
          }, ["to", "subject", "body"]), True),
    # ---- google sheets ----
    _spec("sheets_read", "google_sheets",
          "Google Sheet ke values padho. Env: GOOGLE_SHEETS_TOKEN (OAuth) ya GOOGLE_SHEETS_API_KEY "
          "(sirf public sheet ke liye). spreadsheet_id sheet ke URL me hota hai.",
          _params({
              "spreadsheet_id": _p("string", "Sheet ki ID (URL se)"),
              "range": _p("string", "Range jaise Sheet1!A1:D20, default A1:Z100"),
          }, ["spreadsheet_id"]), False),
    _spec("sheets_append", "google_sheets",
          "Google Sheet me nayi rows jodo (append). Approval lagega. Env: GOOGLE_SHEETS_TOKEN chahiye, "
          "API key se likhna nahi hota.",
          _params({
              "spreadsheet_id": _p("string", "Sheet ki ID"),
              "range": _p("string", "Range jaise Sheet1!A1, default A1"),
              "values": _p("array", "Rows ki list, har row values ki list: [[\"a\",1],[\"b\",2]]"),
              "row": _p("array", "Ek hi row ho to ye do: [\"a\", 1]"),
          }, ["spreadsheet_id"]), True),
    # ---- dropbox ----
    _spec("dropbox_list", "dropbox",
          "Dropbox folder ki files list karo. Env: DROPBOX_TOKEN. Note: Dropbox API ye POST se karta hai "
          "(list_folder) lekin ye sirf padhna hai, isliye approval nahi lagega.",
          _params({
              "path": _p("string", "Folder path jaise /Documents, khaali matlab root"),
              "recursive": _p("boolean", "Andar ke folders bhi, default false"),
          }), False),
    _spec("dropbox_upload_text", "dropbox",
          "Dropbox par text file upload karo. Approval lagega. Env: DROPBOX_TOKEN.",
          _params({
              "path": _p("string", "File path jaise /notes/blanc.txt"),
              "text": _p("string", "File ka text content"),
          }, ["path", "text"]), True),
    # ---- gitlab ----
    _spec("gitlab_projects", "gitlab",
          "GitLab ke tumhare projects list karo. Env: GITLAB_TOKEN, GITLAB_BASE_URL optional (default https://gitlab.com).",
          _params({"limit": _p("integer", "Kitne projects, default 20")}), False),
    _spec("gitlab_create_issue", "gitlab",
          "GitLab project me issue banao. Approval lagega. Env: GITLAB_TOKEN. project_id number ya namespace/project path.",
          _params({
              "project_id": _p("string", "Project id ya namespace/project"),
              "title": _p("string", "Issue title"),
              "description": _p("string", "Issue ki detail"),
          }, ["project_id", "title"]), True),
    # ---- bitbucket ----
    _spec("bitbucket_repos", "bitbucket",
          "Bitbucket repos list karo. Env: BITBUCKET_USERNAME, BITBUCKET_APP_PASSWORD. "
          "workspace na do to tumhare member repos aayenge.",
          _params({
              "workspace": _p("string", "Optional workspace naam"),
              "limit": _p("integer", "Kitne repos, default 20"),
          }), False),
    # ---- jira ----
    _spec("jira_search", "jira",
          "Jira issues JQL se search karo. Env: JIRA_BASE_URL, JIRA_EMAIL, JIRA_API_TOKEN. "
          "Note: Jira ka naya search endpoint POST hai lekin sirf padhta hai, approval nahi lagega.",
          _params({
              "jql": _p("string", "JQL query, jaise assignee = currentUser() ORDER BY updated DESC"),
              "limit": _p("integer", "Kitne issues, default 20"),
          }, ["jql"]), False),
    _spec("jira_create_issue", "jira",
          "Jira me issue banao. Approval lagega. Env: JIRA_BASE_URL, JIRA_EMAIL, JIRA_API_TOKEN.",
          _params({
              "project_key": _p("string", "Project key jaise ABC"),
              "summary": _p("string", "Issue summary/title"),
              "description": _p("string", "Detail (optional)"),
              "issue_type": _p("string", "Task/Bug/Story, default Task"),
          }, ["project_key", "summary"]), True),
    # ---- linear ----
    _spec("linear_issues", "linear",
          "Linear issues list karo (GraphQL POST, sirf padhna). Env: LINEAR_API_KEY.",
          _params({"limit": _p("integer", "Kitne issues, default 20")}), False),
    _spec("linear_create_issue", "linear",
          "Linear me issue banao. Approval lagega. Env: LINEAR_API_KEY. team_id zaroori hai.",
          _params({
              "team_id": _p("string", "Linear team ki ID"),
              "title": _p("string", "Issue title"),
              "description": _p("string", "Detail (optional)"),
          }, ["team_id", "title"]), True),
    # ---- discord ----
    _spec("discord_send_webhook", "discord",
          "Discord channel me webhook se message bhejo. Approval lagega. Env: DISCORD_WEBHOOK_URL (secret hai, kabhi dikhega nahi).",
          _params({
              "content": _p("string", "Message text"),
              "username": _p("string", "Optional dikhne wala naam"),
          }, ["content"]), True),
    _spec("discord_channel_messages", "discord",
          "Discord channel ke haale ke messages padho (bot token). Env: DISCORD_BOT_TOKEN. Bot us server/channel me hona chahiye.",
          _params({
              "channel_id": _p("string", "Channel ki ID"),
              "limit": _p("integer", "Kitne messages, default 20"),
          }, ["channel_id"]), False),
    # ---- slack ----
    _spec("slack_send_webhook", "slack",
          "Slack channel me webhook se message bhejo. Approval lagega. Env: SLACK_WEBHOOK_URL (secret hai).",
          _params({"text": _p("string", "Message text")}, ["text"]), True),
    _spec("slack_channels", "slack",
          "Slack channels list karo. Env: SLACK_BOT_TOKEN.",
          _params({"limit": _p("integer", "Kitne channels, default 100")}), False),
    # ---- reddit ----
    _spec("reddit_search", "reddit",
          "Reddit par search karo (app-only OAuth). Env: REDDIT_CLIENT_ID, REDDIT_CLIENT_SECRET, REDDIT_USER_AGENT optional.",
          _params({
              "query": _p("string", "Search shabd"),
              "limit": _p("integer", "Kitne results, default 10"),
              "subreddit": _p("string", "Optional: sirf is subreddit me"),
          }, ["query"]), False),
    _spec("reddit_post", "reddit",
          "Reddit par post karo. Approval lagega. Iske liye script-type app + REDDIT_USERNAME/REDDIT_PASSWORD bhi "
          "chahiye (env me), warna saaf error milega - jhoothi success nahi.",
          _params({
              "subreddit": _p("string", "Subreddit naam, r/ ke bina"),
              "title": _p("string", "Post title"),
              "text": _p("string", "Post text"),
          }, ["subreddit", "title"]), True),
    # ---- youtube ----
    _spec("youtube_search", "youtube",
          "YouTube videos search karo. Env: YOUTUBE_API_KEY.",
          _params({
              "query": _p("string", "Search shabd"),
              "limit": _p("integer", "Kitne results, default 10"),
          }, ["query"]), False),
    _spec("youtube_channel", "youtube",
          "YouTube channel ki jaankari (subscribers, videos). Env: YOUTUBE_API_KEY. channel_id ya handle (@naam) do.",
          _params({
              "channel_id": _p("string", "Channel ID (UC...)"),
              "handle": _p("string", "Handle jaise @MrVempiree"),
          }), False),
    # ---- spotify ----
    _spec("spotify_search", "spotify",
          "Spotify par gaane/artist search karo (app-only token). Env: SPOTIFY_CLIENT_ID, SPOTIFY_CLIENT_SECRET.",
          _params({
              "query": _p("string", "Search shabd"),
              "type": _p("string", "track/artist/album/playlist, default track"),
              "limit": _p("integer", "Kitne results, default 10"),
          }, ["query"]), False),
    # ---- notion ----
    _spec("notion_search", "notion",
          "Notion pages/databases search karo. POST hai lekin sirf padhna hai. Env: NOTION_TOKEN. "
          "Integration ko page share karna padta hai warna kuch nahi dikhega.",
          _params({
              "query": _p("string", "Search shabd, khaali matlab sab"),
              "limit": _p("integer", "Kitne results, default 10"),
          }), False),
    _spec("notion_create_page", "notion",
          "Notion page banao. Approval lagega. Env: NOTION_TOKEN. parent_page_id (page ke andar) ya database_id do.",
          _params({
              "title": _p("string", "Page title"),
              "parent_page_id": _p("string", "Parent page ki ID"),
              "database_id": _p("string", "Database ki ID (parent_page_id ki jagah)"),
              "title_property": _p("string", "Database me title property ka naam, default Name"),
              "text": _p("string", "Page ke andar pehla paragraph (optional)"),
          }, ["title"]), True),
    # ---- trello ----
    _spec("trello_boards", "trello",
          "Trello boards list karo. Env: TRELLO_API_KEY, TRELLO_TOKEN.",
          _params({}), False),
    _spec("trello_create_card", "trello",
          "Trello list me card banao. Approval lagega. Env: TRELLO_API_KEY, TRELLO_TOKEN. list_id board se milega.",
          _params({
              "list_id": _p("string", "List ki ID"),
              "name": _p("string", "Card ka naam"),
              "description": _p("string", "Card detail (optional)"),
          }, ["list_id", "name"]), True),
    # ---- todoist ----
    _spec("todoist_tasks", "todoist",
          "Todoist ke active tasks list karo. Env: TODOIST_TOKEN.",
          _params({"project_id": _p("string", "Optional project id filter")}), False),
    _spec("todoist_add_task", "todoist",
          "Todoist me task jodo. Approval lagega. Env: TODOIST_TOKEN.",
          _params({
              "content": _p("string", "Task kya hai"),
              "description": _p("string", "Detail (optional)"),
              "due_string": _p("string", "Kab, jaise tomorrow 5pm (optional)"),
              "project_id": _p("string", "Optional project id"),
          }, ["content"]), True),
    # ---- airtable ----
    _spec("airtable_list_records", "airtable",
          "Airtable table ke records padho. Env: AIRTABLE_TOKEN. base_id app... se shuru hota hai.",
          _params({
              "base_id": _p("string", "Base ID"),
              "table": _p("string", "Table naam ya ID"),
              "limit": _p("integer", "Kitne records, default 20"),
          }, ["base_id", "table"]), False),
    _spec("airtable_create_record", "airtable",
          "Airtable me record banao. Approval lagega. Env: AIRTABLE_TOKEN. fields column-naam -> value ka dict hai.",
          _params({
              "base_id": _p("string", "Base ID"),
              "table": _p("string", "Table naam ya ID"),
              "fields": _p("object", "Column naam -> value"),
          }, ["base_id", "table", "fields"]), True),
    # ---- supabase ----
    _spec("supabase_select", "supabase",
          "Supabase table se rows padho (REST). Env: SUPABASE_URL, SUPABASE_KEY. CHEYAVNI: service_role key "
          "RLS ko bypass kar deti hai - ho sake to anon key + RLS policy use karo, service key kabhi share mat karo.",
          _params({
              "table": _p("string", "Table naam"),
              "select": _p("string", "Columns, default *"),
              "limit": _p("integer", "Kitni rows, default 20"),
              "filter": _p("string", "Optional PostgREST filter, jaise id=eq.5"),
          }, ["table"]), False),
    _spec("supabase_insert", "supabase",
          "Supabase table me row daalo. Approval lagega. Env: SUPABASE_URL, SUPABASE_KEY (service_role key RLS bypass karti hai, sambhal ke).",
          _params({
              "table": _p("string", "Table naam"),
              "record": _p("object", "Column -> value ka dict"),
          }, ["table", "record"]), True),
    # ---- hackerone ----
    _spec("hackerone_programs", "hackerone",
          "HackerOne programs list karo. Env: HACKERONE_USERNAME, HACKERONE_TOKEN (API token settings se banta hai).",
          _params({"limit": _p("integer", "Kitne programs, default 25")}), False),
    _spec("hackerone_reports", "hackerone",
          "HackerOne par tumhari reports ki list/status. Env: HACKERONE_USERNAME, HACKERONE_TOKEN.",
          _params({"limit": _p("integer", "Kitni reports, default 25")}), False),
    # ---- bugcrowd / patchstack / wordfence (guided, no fake API) ----
    _spec("bugcrowd_status", "bugcrowd",
          "Bugcrowd status. Sach: researcher ke liye public API bahut limited hai. BUGCROWD_TOKEN env me ho to "
          "API try hoga, warna website se check karne ke guided steps milenge. Jhoothi success kabhi nahi.",
          _params({}), False),
    _spec("patchstack_guide", "patchstack",
          "Patchstack par WordPress plugin vulnerability submit karne ke guided steps. Koi API submission nahi hota - "
          "asal submit Patchstack website se hoga, Blanc tracker me entry ke liye steps dega.",
          _params({
              "plugin": _p("string", "Optional plugin naam/slug"),
              "vuln_type": _p("string", "Optional vulnerability type"),
          }), False),
    _spec("wordfence_guide", "wordfence",
          "Wordfence ko WordPress vulnerability report karne ke guided steps. Koi API submission nahi - asal report "
          "Wordfence ke official disclosure raaste se jayegi, Blanc tracker steps dega.",
          _params({
              "plugin": _p("string", "Optional plugin naam/slug"),
              "vuln_type": _p("string", "Optional vulnerability type"),
          }), False),
    # ---- webhook / rss / weather / crypto ----
    _spec("webhook_send", "webhook",
          "Kisi bhi URL par webhook POST bhejo (n8n, Make, apna server...). Approval lagega, URL ka host dikhaya jayega.",
          _params({
              "url": _p("string", "Webhook URL (https)"),
              "payload": _p("object", "JSON payload"),
              "text": _p("string", "Payload ki jagah plain text"),
              "headers": _p("object", "Optional extra headers"),
          }, ["url"]), True),
    _spec("rss_read", "rss",
          "RSS/Atom feed padho - taaza posts ke title aur link. Koi key nahi chahiye.",
          _params({
              "url": _p("string", "Feed URL"),
              "limit": _p("integer", "Kitne items, default 10"),
          }, ["url"]), False),
    _spec("weather_now", "weather",
          "Abhi ka mausam (Open-Meteo, koi key nahi). latitude/longitude na do to default Bareilly, UP ke "
          "approx coordinates (28.367, 79.4304) use honge - ye default hai, tumhari asal location nahi.",
          _params({
              "latitude": _p("number", "Latitude, default 28.367 (Bareilly approx)"),
              "longitude": _p("number", "Longitude, default 79.4304 (Bareilly approx)"),
              "timezone": _p("string", "Timezone, default Asia/Kolkata"),
          }), False),
    _spec("crypto_price", "crypto_price",
          "Crypto ki public price (Kraken ticker, sirf padhna). Ye sirf paper trading / analysis ke liye hai - "
          "asal trading Blanc kabhi nahi karta, koi trading connector hai hi nahi.",
          _params({"pair": _p("string", "Pair jaise XBTUSD, ETHUSD ya BTC; default XBTUSD")}), False),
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

# Har tool ke liye env groups: har group me se ek key honi chahiye.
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

# Ek-of-alternatives argument groups (approval se pehle check hote hain).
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
# JSON/text me token jaisi cheez echo ho jaye to bhi scrub.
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
    """Secret ke wo hisse bhi jo akele echo ho sakte hain.

    Webhook URL poora scrub karna kaafi nahi - server sirf aakhri token
    hissa echo kar de to wo bhi rukna chahiye. Query values bhi.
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
            # URL ke query me token ho sakta hai (webhook url) - echo scrub karo.
            parsed = urllib.parse.urlparse(node)
            for _key, values in urllib.parse.parse_qs(parsed.query).items():
                secrets.extend(v for v in values if len(v) >= 4)

    walk(args or {})
    # Lambe pehle, taaki chhota hissa bade ko aadha na kaate.
    return sorted(set(secrets), key=len, reverse=True)


def _scrub(text, secrets):
    out = str(text if text is not None else "")
    for secret in secrets or []:
        if secret and len(secret) >= 4:
            out = out.replace(secret, "***")
    out = _SECRET_FIELD_RE.sub(r"\1***\2", out)
    # URL query me key/token echo ho to scrub.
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
        return "(khaali jawab)"
    try:
        parsed = json.loads(text)
        text = json.dumps(parsed, indent=2, ensure_ascii=False)
    except Exception:
        pass
    if len(text) > limit:
        text = text[:limit] + "\n... (jawab lamba tha, kaat diya)"
    return text


def _api_result(ctx, status, text, ok_prefix, fail_hint=""):
    if 200 <= status < 300:
        return f"{ok_prefix}\n{_pretty(text)}"
    hint = f" {fail_hint}" if fail_hint else ""
    return (f"Kaam nahi hua, Lavish (HTTP {status}).{hint}\n"
            f"Server ka jawab: {_pretty(text, 1500)}")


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
            missing.append(" ya ".join(group))
    if not missing:
        return ""
    display = _DISPLAY.get(spec["connector_id"], spec["connector_id"])
    return (f"pehle Connectors page se {display} connect karo, Lavish. "
            f"Missing hai: {', '.join(missing)}. "
            f"Key sirf Connectors page/.env me daalo, chat me kabhi mat bhejo.")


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
        # Query kabhi nahi dikhate - usme token ho sakta hai.
        bits.append(f"url host: {parsed.netloc or '(galat url)'}")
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
        import blanc_catalog  # dusra module, ho to use karo, na ho to fallback
        return blanc_catalog
    except Exception:
        return None


def _catalog_call(func, candidates):
    """Unknown signature wale catalog function ko naam dekh ke kwargs se bulao."""
    import inspect
    try:
        params = inspect.signature(func).parameters
    except Exception:
        return func()
    if any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()):
        return func(**candidates)
    kwargs = {k: v for k, v in candidates.items() if k in params}
    # Required positional jo candidates me nahi hai -> chhod do, fallback chalega.
    for name, param in params.items():
        if (param.default is inspect.Parameter.empty
                and param.kind in (param.POSITIONAL_ONLY, param.POSITIONAL_OR_KEYWORD)
                and name not in kwargs):
            raise TypeError(f"catalog function ko {name} chahiye jo hamare paas nahi")
    return func(**kwargs)


def _connector_configured(connector_id, env):
    """Fallback status: is connector ke kisi tool ki env requirements poori hain?"""
    tools = [s for s in TOOL_SPECS if s["connector_id"] == connector_id]
    needs_key = [s for s in tools if _ENV_REQUIREMENTS.get(s["name"])]
    if not needs_key:
        return "key nahi chahiye, taiyaar hai"
    if any(not _missing_config(s, env) for s in needs_key):
        return "connect hai"
    return "connect nahi hai"


def _format_catalog_entries(entries):
    lines = ["Connectors (secret kabhi nahi dikhta):"]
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
    lines = ["Connectors (extra platforms) - status ke saath:"]
    for connector_id in CONNECTOR_IDS:
        tools = [s["name"] for s in TOOL_SPECS if s["connector_id"] == connector_id]
        lines.append(f"- {_DISPLAY.get(connector_id, connector_id)} [{connector_id}]: "
                     f"{_connector_configured(connector_id, ctx.env)} | tools: {', '.join(tools)}")
    lines.append("Gmail/GitHub/Calendar/Drive/Docs/X/Telegram/WhatsApp purane connectors me hain, yahan duplicate nahi kiye.")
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
                    text = (f"Connector status, Lavish - kul {counts.get('total', '?')}, "
                            f"ready {counts.get('ready', 0)}, configured "
                            f"{counts.get('configured', 0)}, setup baki "
                            f"{counts.get('not_configured', 0)}")
                    if ready:
                        text += ". Chal rahe hain: " + ", ".join(ready)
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
                            line += ("\nYe abhi connected nahi hai, Lavish - pehle "
                                     "Connectors page se connect karo, secret chat me mat bhejna.")
                        return line
            except Exception:
                pass
    ids = [wanted] if wanted else CONNECTOR_IDS
    lines = []
    for connector_id in ids:
        if connector_id not in CONNECTOR_IDS:
            lines.append(f"{connector_id}: ye connector extra list me nahi hai, Lavish.")
            continue
        lines.append(f"{_DISPLAY.get(connector_id, connector_id)} [{connector_id}]: "
                     f"{_connector_configured(connector_id, ctx.env)} (keys kabhi nahi dikhti)")
    return "\n".join(lines)


def _h_connector_call(ctx):
    connector_id = str(ctx.arg("connector_id")).strip()
    action = str(ctx.arg("action")).strip()
    call_args = ctx.args.get("args") if isinstance(ctx.args.get("args"), dict) else {}
    catalog = _load_catalog()
    func = getattr(catalog, "call_custom_connector", None) if catalog else None
    if not callable(func):
        return ("Custom connector abhi available nahi hai, Lavish - blanc_catalog module "
                "nahi mila, isliye main jhoothi success nahi bolunga. Pehle Connectors page "
                "se custom connector banao, phir ye chalega.")
    # Approval execute_connector_tool me pehle hi mil chuka hai (write tool
    # hai), isliye catalog ko dobara approval nahi mangne dete.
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
                   or "Custom connector call fail ho gayi, Lavish.")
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
            return f"'{query}' ke liye Outlook me koi mail nahi mila, Lavish."
        import email as email_lib
        lines = [f"Outlook ke sabse naye {len(ids)} mail:"]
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
                         f"\nSubject: {message.get('Subject', '(bina subject)')}"
                         f"\nDate: {message.get('Date', '(unknown)')}")
        return "\n".join(lines)
    except Exception as exc:
        return (f"Outlook mail padh nahi paya, Lavish. Microsoft kai accounts par app password "
                f"ya OAuth mangta hai - normal password band ho sakta hai, wo check karo. "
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
        return "Sahi email address do, Lavish - kisko bhejna hai ye saaf nahi hai."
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
        return f"Outlook se mail bhej diya gaya, Lavish: {to}"
    except Exception as exc:
        return (f"Outlook mail bhej nahi paya, Lavish. App password/OAuth wala masla ho sakta hai. "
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
    return _call(ctx, "GET", url, headers, "Sheet ke values:",
                 fail_hint="Sheet id, range aur token/API key check karo (API key sirf public sheet padhti hai).")


def _h_sheets_append(ctx):
    sheet_id = _quote(ctx.arg("spreadsheet_id"))
    rng = _quote(ctx.arg("range", "A1") or "A1")
    values = ctx.args.get("values")
    if not values and ctx.args.get("row") is not None:
        values = [ctx.args["row"]]
    url = (f"https://sheets.googleapis.com/v4/spreadsheets/{sheet_id}/values/{rng}"
           f":append?valueInputOption=USER_ENTERED")
    headers = {"Authorization": f"Bearer {_env(ctx.env, 'GOOGLE_SHEETS_TOKEN')}"}
    return _call(ctx, "POST", url, headers, "Sheet me rows jod di gayi, Lavish:",
                 body={"values": values},
                 fail_hint="Token ka scope aur sheet par edit access check karo.")


def _dropbox_headers(ctx):
    return {"Authorization": f"Bearer {_env(ctx.env, 'DROPBOX_TOKEN')}"}


def _h_dropbox_list(ctx):
    path = str(ctx.arg("path", "") or "").strip()
    if path and not path.startswith("/"):
        path = "/" + path
    # POST hai lekin sirf padhna hai (list_folder) - isliye read tool hai.
    return _call(ctx, "POST", "https://api.dropboxapi.com/2/files/list_folder",
                 _dropbox_headers(ctx), "Dropbox files:",
                 body={"path": path, "recursive": bool(ctx.args.get("recursive"))},
                 fail_hint="Token aur path check karo.")


def _h_dropbox_upload(ctx):
    path = str(ctx.arg("path")).strip()
    if not path.startswith("/"):
        path = "/" + path
    headers = _dropbox_headers(ctx)
    headers["Content-Type"] = "application/octet-stream"
    headers["Dropbox-API-Arg"] = json.dumps(
        {"path": path, "mode": "add", "autorename": True, "mute": False})
    return _call(ctx, "POST", "https://content.dropboxapi.com/2/files/upload",
                 headers, f"Dropbox par file upload ho gayi, Lavish: {path}",
                 raw=str(ctx.arg("text", "") or ""),
                 fail_hint="Token ka files.content.write scope check karo.")


# ------------------------------------------------------------------ gitlab / bitbucket


def _gitlab_base(ctx):
    return (_env(ctx.env, "GITLAB_BASE_URL") or "https://gitlab.com").rstrip("/")


def _h_gitlab_projects(ctx):
    headers = {"PRIVATE-TOKEN": _env(ctx.env, "GITLAB_TOKEN")}
    url = (f"{_gitlab_base(ctx)}/api/v4/projects?membership=true"
           f"&per_page={ctx.limit(20)}&order_by=last_activity_at")
    return _call(ctx, "GET", url, headers, "GitLab projects:",
                 fail_hint="Token check karo.")


def _h_gitlab_issue(ctx):
    headers = {"PRIVATE-TOKEN": _env(ctx.env, "GITLAB_TOKEN")}
    project = _quote(ctx.arg("project_id"))
    body = {"title": str(ctx.arg("title"))}
    if ctx.arg("description"):
        body["description"] = str(ctx.arg("description"))
    return _call(ctx, "POST", f"{_gitlab_base(ctx)}/api/v4/projects/{project}/issues",
                 headers, "GitLab issue ban gaya, Lavish:", body=body,
                 fail_hint="Project id aur token ka api scope check karo.")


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
                 fail_hint="Username aur app password (normal password nahi) check karo.")


# ------------------------------------------------------------------ jira / linear


def _jira_headers(ctx):
    return {"Authorization": _basic(ctx, _env(ctx.env, "JIRA_EMAIL"),
                                     _env(ctx.env, "JIRA_API_TOKEN")),
            "Accept": "application/json"}


def _jira_base(ctx):
    return _env(ctx.env, "JIRA_BASE_URL").rstrip("/")


def _h_jira_search(ctx):
    # Naya Jira Cloud search endpoint POST hai, lekin sirf padhta hai.
    body = {"jql": str(ctx.arg("jql")), "maxResults": ctx.limit(20),
            "fields": ["summary", "status", "assignee", "updated"]}
    return _call(ctx, "POST", f"{_jira_base(ctx)}/rest/api/3/search/jql",
                 _jira_headers(ctx), "Jira issues:", body=body,
                 fail_hint="JQL, base URL aur API token check karo.")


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
                 _jira_headers(ctx), "Jira issue ban gaya, Lavish:",
                 body={"fields": fields},
                 fail_hint="Project key aur issue type check karo.")


def _linear_headers(ctx):
    # Personal API key seedha Authorization me jati hai, Bearer nahi lagta.
    return {"Authorization": _env(ctx.env, "LINEAR_API_KEY")}


def _h_linear_issues(ctx):
    query = ("query($first:Int!){ issues(first:$first){ nodes{ id identifier "
             "title url state{name} assignee{name} } } }")
    return _call(ctx, "POST", "https://api.linear.app/graphql", _linear_headers(ctx),
                 "Linear issues:",
                 body={"query": query, "variables": {"first": ctx.limit(20)}},
                 fail_hint="API key check karo.")


def _h_linear_issue(ctx):
    mutation = ("mutation($input:IssueCreateInput!){ issueCreate(input:$input){ "
                "success issue{ id identifier title url } } }")
    issue_input = {"teamId": str(ctx.arg("team_id")).strip(),
                   "title": str(ctx.arg("title"))}
    if ctx.arg("description"):
        issue_input["description"] = str(ctx.arg("description"))
    return _call(ctx, "POST", "https://api.linear.app/graphql", _linear_headers(ctx),
                 "Linear issue ban gaya, Lavish:",
                 body={"query": mutation, "variables": {"input": issue_input}},
                 fail_hint="Team id check karo.")


# ------------------------------------------------------------------ discord / slack


def _h_discord_webhook(ctx):
    body = {"content": str(ctx.arg("content"))[:2000]}
    if ctx.arg("username"):
        body["username"] = str(ctx.arg("username"))
    return _call(ctx, "POST", _env(ctx.env, "DISCORD_WEBHOOK_URL"), {},
                 "Discord par message bhej diya, Lavish:", body=body,
                 fail_hint="Webhook URL check karo (channel settings se banta hai).")


def _h_discord_messages(ctx):
    headers = {"Authorization": f"Bot {_env(ctx.env, 'DISCORD_BOT_TOKEN')}"}
    url = (f"https://discord.com/api/v10/channels/{_quote(ctx.arg('channel_id'))}"
           f"/messages?limit={ctx.limit(20)}")
    return _call(ctx, "GET", url, headers, "Discord messages:",
                 fail_hint="Bot us server/channel me hai aur use padhne ki permission hai, ye check karo.")


def _h_slack_webhook(ctx):
    return _call(ctx, "POST", _env(ctx.env, "SLACK_WEBHOOK_URL"), {},
                 "Slack par message bhej diya, Lavish:",
                 body={"text": str(ctx.arg("text"))},
                 fail_hint="Webhook URL check karo.")


def _h_slack_channels(ctx):
    headers = {"Authorization": f"Bearer {_env(ctx.env, 'SLACK_BOT_TOKEN')}"}
    url = f"https://slack.com/api/conversations.list?limit={ctx.limit(100)}"
    return _call(ctx, "GET", url, headers, "Slack channels:",
                 fail_hint="Bot token aur channels:read scope check karo.")


# ------------------------------------------------------------------ reddit / spotify (OAuth token flow)


def _oauth_token(ctx, url, basic_user, basic_pass, form, extra_headers=None):
    """Token lao; token ctx.secrets me jata hai taaki output me kabhi na aaye.
    Wapas (token, error_text) - dono me se ek khaali hoga."""
    headers = {"Authorization": _basic(ctx, basic_user, basic_pass)}
    headers.update(extra_headers or {})
    status, text = ctx.request("POST", url, headers, form=form)
    if not (200 <= status < 300):
        return "", _api_result(ctx, status, text, "",
                               "Client id/secret check karo.")
    try:
        token = json.loads(text).get("access_token", "")
    except Exception:
        token = ""
    if not token:
        return "", "Token nahi mila, Lavish - app type aur keys check karo."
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
        return f"Reddit token nahi mila, Lavish.\n{error}"
    query = urllib.parse.urlencode(
        {"q": str(ctx.arg("query")), "limit": ctx.limit(10), "sort": "relevance"})
    subreddit = str(ctx.arg("subreddit", "") or "").strip().strip("/")
    base = (f"https://oauth.reddit.com/r/{_quote(subreddit)}/search?restrict_sr=1&"
            if subreddit else "https://oauth.reddit.com/search?")
    headers = {"Authorization": f"Bearer {token}", "User-Agent": _reddit_ua(ctx)}
    return _call(ctx, "GET", base + query, headers, "Reddit search results:",
                 fail_hint="App type (script/web) aur keys check karo.")


def _h_reddit_post(ctx):
    # Approval execute_connector_tool me pehle hi ho chuka hai - token fetch
    # bhi approval ke baad hi hota hai, bina approval koi transport call nahi.
    token, error = _oauth_token(
        ctx, "https://www.reddit.com/api/v1/access_token",
        _env(ctx.env, "REDDIT_CLIENT_ID"), _env(ctx.env, "REDDIT_CLIENT_SECRET"),
        {"grant_type": "password",
         "username": _env(ctx.env, "REDDIT_USERNAME"),
         "password": _env(ctx.env, "REDDIT_PASSWORD")},
        {"User-Agent": _reddit_ua(ctx)})
    if error:
        return ("Reddit post nahi hua, Lavish - password grant fail hua. Iske liye "
                "script-type Reddit app aur sahi username/password chahiye, aur account "
                f"par 2FA ho to ye raasta band ho sakta hai.\n{error}")
    form = {"sr": str(ctx.arg("subreddit")).strip().strip("/").removeprefix("r/"),
            "kind": "self", "title": str(ctx.arg("title")),
            "text": str(ctx.arg("text", "") or ""), "api_type": "json"}
    headers = {"Authorization": f"Bearer {token}", "User-Agent": _reddit_ua(ctx)}
    return _call(ctx, "POST", "https://oauth.reddit.com/api/submit", headers,
                 "Reddit post bhej diya, Lavish:", form=form,
                 fail_hint="Subreddit ke rules aur karma requirement check karo.")


def _h_spotify_search(ctx):
    token, error = _oauth_token(
        ctx, "https://accounts.spotify.com/api/token",
        _env(ctx.env, "SPOTIFY_CLIENT_ID"), _env(ctx.env, "SPOTIFY_CLIENT_SECRET"),
        {"grant_type": "client_credentials"})
    if error:
        return f"Spotify token nahi mila, Lavish.\n{error}"
    search_type = str(ctx.arg("type", "track") or "track").strip()
    if search_type not in ("track", "artist", "album", "playlist"):
        search_type = "track"
    query = urllib.parse.urlencode(
        {"q": str(ctx.arg("query")), "type": search_type, "limit": ctx.limit(10, 50)})
    headers = {"Authorization": f"Bearer {token}"}
    return _call(ctx, "GET", f"https://api.spotify.com/v1/search?{query}", headers,
                 "Spotify results:", fail_hint="Client id/secret check karo.")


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
                 fail_hint="API key aur YouTube Data API v3 enable hai ya nahi, check karo.")


def _h_youtube_channel(ctx):
    params = {"part": "snippet,statistics"}
    if ctx.arg("channel_id"):
        params["id"] = str(ctx.arg("channel_id")).strip()
    else:
        handle = str(ctx.arg("handle")).strip()
        params["forHandle"] = handle if handle.startswith("@") else "@" + handle
    return _call(ctx, "GET", _youtube_url(ctx, "channels", params), {},
                 "YouTube channel:", fail_hint="Channel id/handle check karo.")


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
                 fail_hint="Integration ko page share kiya hai ya nahi, check karo.")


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
                 "Notion page ban gaya, Lavish:", body=body,
                 fail_hint="Parent page/database integration se share hai ya nahi, check karo.")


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
                 fail_hint="API key aur token check karo.")


def _h_trello_card(ctx):
    body = {"idList": str(ctx.arg("list_id")).strip(), "name": str(ctx.arg("name"))}
    if ctx.arg("description"):
        body["desc"] = str(ctx.arg("description"))
    return _call(ctx, "POST", f"https://api.trello.com/1/cards?{_trello_auth_query(ctx)}",
                 {}, "Trello card ban gaya, Lavish:", body=body,
                 fail_hint="List id check karo.")


def _todoist_headers(ctx):
    return {"Authorization": f"Bearer {_env(ctx.env, 'TODOIST_TOKEN')}"}


def _h_todoist_tasks(ctx):
    url = "https://api.todoist.com/rest/v2/tasks"
    if ctx.arg("project_id"):
        url += "?project_id=" + _quote(ctx.arg("project_id"))
    return _call(ctx, "GET", url, _todoist_headers(ctx), "Todoist tasks:",
                 fail_hint="Token check karo.")


def _h_todoist_add(ctx):
    body = {"content": str(ctx.arg("content"))}
    for key in ("description", "due_string", "project_id"):
        if ctx.arg(key):
            body[key] = str(ctx.arg(key))
    return _call(ctx, "POST", "https://api.todoist.com/rest/v2/tasks",
                 _todoist_headers(ctx), "Todoist task jod diya, Lavish:", body=body,
                 fail_hint="Token check karo.")


# ------------------------------------------------------------------ airtable / supabase


def _airtable_url(ctx):
    return (f"https://api.airtable.com/v0/{_quote(ctx.arg('base_id'))}"
            f"/{_quote(ctx.arg('table'))}")


def _h_airtable_list(ctx):
    headers = {"Authorization": f"Bearer {_env(ctx.env, 'AIRTABLE_TOKEN')}"}
    url = f"{_airtable_url(ctx)}?maxRecords={ctx.limit(20)}"
    return _call(ctx, "GET", url, headers, "Airtable records:",
                 fail_hint="Base id, table naam aur token ka scope check karo.")


def _h_airtable_create(ctx):
    headers = {"Authorization": f"Bearer {_env(ctx.env, 'AIRTABLE_TOKEN')}"}
    fields = ctx.args.get("fields") if isinstance(ctx.args.get("fields"), dict) else {}
    return _call(ctx, "POST", _airtable_url(ctx), headers,
                 "Airtable record ban gaya, Lavish:",
                 body={"records": [{"fields": fields}]},
                 fail_hint="Column naam bilkul waisi hi hone chahiye jaise table me hain.")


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
                 fail_hint="Table naam, key aur RLS policy check karo.")


def _h_supabase_insert(ctx):
    record = ctx.args.get("record") if isinstance(ctx.args.get("record"), dict) else {}
    headers = _supabase_headers(ctx, {"Prefer": "return=representation"})
    return _call(ctx, "POST", _supabase_table_url(ctx), headers,
                 "Supabase me row daal di, Lavish:", body=record,
                 fail_hint="Column naam aur RLS policy check karo.")


# ------------------------------------------------------------------ hackerone / bugcrowd / guides


def _hackerone_headers(ctx):
    return {"Authorization": _basic(ctx, _env(ctx.env, "HACKERONE_USERNAME"),
                                     _env(ctx.env, "HACKERONE_TOKEN")),
            "Accept": "application/json"}


def _h_hackerone_programs(ctx):
    url = (f"https://api.hackerone.com/v1/hackers/programs"
           f"?page[size]={ctx.limit(25)}")
    return _call(ctx, "GET", url, _hackerone_headers(ctx), "HackerOne programs:",
                 fail_hint="Username aur API token check karo.")


def _h_hackerone_reports(ctx):
    url = (f"https://api.hackerone.com/v1/hackers/me/reports"
           f"?page[size]={ctx.limit(25)}")
    return _call(ctx, "GET", url, _hackerone_headers(ctx), "HackerOne reports:",
                 fail_hint="Username aur API token check karo.")


def _h_bugcrowd_status(ctx):
    token = _env(ctx.env, "BUGCROWD_TOKEN", "BUGCROWD_API_TOKEN")
    guide = (
        "Bugcrowd ka sach, Lavish: researcher ke liye public API bahut limited hai - "
        "submissions ka status aam taur par website se hi dikhta hai, koi bharosemand "
        "public API nahi hai jisse main status la sakun.\n"
        "Guided steps:\n"
        "1. bugcrowd.com par login karo.\n"
        "2. Apni profile/submissions wale hisse me report ka status dekho "
        "(triaged, rewarded, duplicate wahi dikhega).\n"
        "3. Jo status dikhe, Blanc ke bug bounty tracker me wahi likh do, taaki "
        "held/sent/rewarded ki ginti sahi rahe.\n"
        "Main jhoothi API success nahi bolunga - jo website par hai wahi sach hai.")
    if not token:
        return guide
    ctx.add_secret(token)
    headers = {"Authorization": f"Token {token}", "Accept": "application/json"}
    status, text = ctx.request("GET", "https://api.bugcrowd.com/submissions", headers)
    if 200 <= status < 300:
        return ("Bugcrowd API se jawab aaya, Lavish (dhyan: ye endpoint account type par "
                f"depend karta hai, website se cross-check kar lena):\n{_pretty(text)}")
    return (f"Bugcrowd API try kiya lekin kaam nahi hua (HTTP {status}), Lavish - "
            f"researcher public API limited hone ki wajah se ye aam baat hai.\n{guide}")


def _h_patchstack_guide(ctx):
    plugin = str(ctx.arg("plugin", "") or "").strip()
    vuln_type = str(ctx.arg("vuln_type", "") or "").strip()
    subject = f" ({plugin}{', ' + vuln_type if vuln_type else ''})" if plugin else ""
    return (
        f"Patchstack submission guide{subject}, Lavish:\n"
        "Sach pehle: Patchstack par report submit karne ki koi public API nahi hai jo "
        "Blanc chala sake - asal submission Patchstack ki website se tumhe khud karna hoga. "
        "Main jhootha 'submit ho gaya' kabhi nahi bolunga.\n"
        "Steps:\n"
        "1. Pehle duplicate check: Patchstack vulnerability database me plugin ka naam "
        "search karo - wahi bug pehle se listed ho to naya report mat bhejo.\n"
        "2. Patchstack par researcher account se login karke vulnerability submission "
        "form kholo (WordPress plugin/theme ke liye hota hai).\n"
        "3. Form me ye saaf likho: plugin slug, affected version, vulnerability type, "
        "proof-of-concept steps, aur impact. PoC apne local/test site par dikhao, "
        "kisi asal site par nuksan wala test kabhi nahi.\n"
        "4. Submit ke baad jo reference/status mile, Blanc ke bug bounty tracker me "
        "entry banao: platform=Patchstack, plugin, type, date, status=submitted.\n"
        "5. Ek hi bug ek hi platform par bhejo (best profit/goodwill wala chuno), aur "
        "platform submission ke baad vendor ko mail karna mat bhoolo.\n"
        "6. Patchstack ka jawab aaye to tracker status update karo - valid/rewarded/"
        "duplicate jo bhi ho, wahi likho.")


def _h_wordfence_guide(ctx):
    plugin = str(ctx.arg("plugin", "") or "").strip()
    vuln_type = str(ctx.arg("vuln_type", "") or "").strip()
    subject = f" ({plugin}{', ' + vuln_type if vuln_type else ''})" if plugin else ""
    return (
        f"Wordfence report guide{subject}, Lavish:\n"
        "Sach pehle: Wordfence ko vulnerability report karne ki koi public API nahi hai "
        "jo Blanc chala sake - asal report Wordfence ke official disclosure raaste se "
        "jayegi, jo unki website par diya hota hai (raasta badal sakta hai, isliye "
        "website par current page confirm kar lena). Main jhootha 'report bhej diya' "
        "kabhi nahi bolunga.\n"
        "Steps:\n"
        "1. Pehle duplicate check: Wordfence Intelligence vulnerability database me "
        "plugin search karo - pehle se listed ho to dobara mat bhejo.\n"
        "2. Wordfence ki website par vulnerability disclosure/submission wala official "
        "page kholo aur wahi form/raasta use karo jo wahan diya hai.\n"
        "3. Report me ye saaf likho: plugin slug, affected version, vulnerability type, "
        "proof-of-concept steps, impact. PoC sirf apne local/test setup par, asal site "
        "par nuksan wala test kabhi nahi.\n"
        "4. Bhejne ke baad Blanc ke bug bounty tracker me entry banao: "
        "platform=Wordfence, plugin, type, date, status=submitted.\n"
        "5. Ek hi bug ek hi platform par (Patchstack ya Wordfence, dono par nahi), aur "
        "uske baad vendor mail bhi karo.\n"
        "6. Jawab aaye to tracker status update karo - jo sach ho wahi.")


# ------------------------------------------------------------------ webhook / rss / weather / crypto


def _h_webhook_send(ctx):
    url = str(ctx.arg("url")).strip()
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return "Webhook URL sahi nahi hai, Lavish - https:// se shuru hona chahiye."
    headers = {}
    extra = ctx.args.get("headers")
    if isinstance(extra, dict):
        for key, value in extra.items():
            headers[str(key)] = str(value)
    if isinstance(ctx.args.get("payload"), (dict, list)):
        return _call(ctx, "POST", url, headers,
                     f"Webhook bhej diya, Lavish ({parsed.netloc}):",
                     body=ctx.args["payload"], fail_hint="URL aur payload check karo.")
    headers.setdefault("Content-Type", "text/plain; charset=utf-8")
    return _call(ctx, "POST", url, headers,
                 f"Webhook bhej diya, Lavish ({parsed.netloc}):",
                 raw=str(ctx.arg("text", "") or ""), fail_hint="URL check karo.")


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
    """RSS 2.0 aur Atom dono parse karo. Wapas [{title, link, date}, ...]."""
    root = ET.fromstring(text)
    items = []
    for element in root.iter():
        if _local_name(element.tag) in ("item", "entry"):
            title = _child_text(element, ("title",))
            link = _child_text(element, ("link",))
            date = _child_text(element, ("pubdate", "published", "updated", "date"))
            if title or link:
                items.append({"title": title or "(bina title)",
                              "link": link, "date": date})
            if len(items) >= limit:
                break
    return items


def _h_rss_read(ctx):
    url = str(ctx.arg("url")).strip()
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return "Feed URL sahi nahi hai, Lavish - https:// se shuru hona chahiye."
    status, text = ctx.request("GET", url, {"Accept": "application/rss+xml, application/atom+xml, text/xml"})
    if not (200 <= status < 300):
        return _api_result(ctx, status, text, "", "Feed URL check karo.")
    try:
        items = parse_rss(text, ctx.limit(10, 50))
    except Exception:
        return "Feed parse nahi hui, Lavish - ye RSS/Atom XML nahi lagti. URL check karo."
    if not items:
        return "Feed me koi item nahi mila, Lavish."
    lines = [f"Feed ke taaza {len(items)} items:"]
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
        return "Latitude/longitude number me do, Lavish."
    if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
        return "Latitude -90..90 aur longitude -180..180 ke beech hona chahiye, Lavish."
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
        return _api_result(ctx, status, text, "", "Coordinates check karo.")
    place = ("Bareilly, UP ke approx coordinates (default - tumhari asal location nahi)"
             if used_default else f"coordinates {latitude}, {longitude}")
    try:
        current = json.loads(text).get("current") or {}
    except Exception:
        current = {}
    if current:
        return (f"Abhi ka mausam ({place}):\n"
                f"- Temperature: {current.get('temperature_2m', '?')}°C "
                f"(mahsoos: {current.get('apparent_temperature', '?')}°C)\n"
                f"- Humidity: {current.get('relative_humidity_2m', '?')}%\n"
                f"- Hawa: {current.get('wind_speed_10m', '?')} km/h\n"
                f"- Samay: {current.get('time', '?')} ({timezone})")
    return f"Mausam ka jawab ({place}):\n{_pretty(text)}"


def _h_crypto_price(ctx):
    pair = str(ctx.arg("pair", "XBTUSD") or "XBTUSD").strip().upper().replace("/", "")
    aliases = {"BTC": "XBTUSD", "XBT": "XBTUSD", "ETH": "ETHUSD", "SOL": "SOLUSD",
               "XRP": "XRPUSD", "DOGE": "DOGEUSD", "ADA": "ADAUSD"}
    pair = aliases.get(pair, pair)
    url = "https://api.kraken.com/0/public/Ticker?" + urllib.parse.urlencode({"pair": pair})
    status, text = ctx.request("GET", url, {})
    label = ("Ye sirf paper trading / analysis ke liye hai, Lavish - asal trading "
             "Blanc kabhi nahi karta.")
    if not (200 <= status < 300):
        return _api_result(ctx, status, text, "", "Pair naam check karo, jaise XBTUSD.")
    try:
        data = json.loads(text)
        result = data.get("result") or {}
        errors = data.get("error") or []
    except Exception:
        data, result, errors = {}, {}, []
    if errors:
        return f"Kraken ne mana kiya, Lavish: {errors}. Pair naam check karo (XBTUSD, ETHUSD...).\n{label}"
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

# Connectors page (catalog) ke env naam -> is module ke env naam. Page se
# bhari key se tool chal jaye, isliye dono naam chalte hain.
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
    """Ek extra connector tool chalao. Hamesha str wapas, kabhi raise nahi.

    Write tools: approve(action_str) True na mile to bina transport call ke
    blocked message. Config missing: Connectors page wala Hinglish message.
    Secrets output me kabhi nahi aate (scrub hote hain).
    """
    args = args if isinstance(args, dict) else {}
    env = _normalize_env(env if isinstance(env, dict) else {})
    spec = _SPEC_BY_NAME.get(str(tool_name or "").strip())
    ctx = _Ctx(str(tool_name or ""), args, env, approve, transport)
    try:
        if spec is None:
            return _scrub(
                f"Ye tool nahi hai, Lavish: {tool_name}. connector_list se saare "
                f"tools dekh lo.", ctx.secrets)

        missing = _missing_config(spec, env)
        if missing:
            # Reddit post ke liye sach aur saaf bolo.
            if spec["name"] == "reddit_post":
                missing += (" Reddit post ke liye script-type app ke saath "
                            "REDDIT_USERNAME/REDDIT_PASSWORD bhi env me chahiye.")
            return _scrub(missing, ctx.secrets)

        required = spec["parameters"].get("required") or []
        absent = [key for key in required
                  if args.get(key) is None
                  or (isinstance(args.get(key), str) and not args[key].strip())]
        for group in _ARG_ALTERNATIVES.get(spec["name"], []):
            if not any(args.get(key) not in (None, "", [], {}) for key in group):
                absent.append(" ya ".join(group))
        if absent:
            return _scrub(
                f"Ye jaankari chahiye, Lavish: {', '.join(absent)}. "
                f"Bina iske {spec['name']} nahi chalega.", ctx.secrets)

        if spec["write"] and not _is_approved(ctx, spec):
            return _scrub(
                f"Ruk gaya, Lavish - {spec['name']} ek write/send wala kaam hai aur "
                f"approval nahi mila, isliye kuch bheja/kiya nahi gaya. "
                f"Approval do to hi aage badhunga.", ctx.secrets)

        handler = _HANDLERS.get(spec["name"])
        if handler is None:  # spec hai par handler nahi - jhoothi success nahi
            return f"{spec['name']} abhi bana nahi hai, Lavish."
        result = handler(ctx)
        return _scrub(result, ctx.secrets)
    except Exception as exc:
        return _scrub(
            f"Kaam nahi hua, Lavish ({tool_name}). Internet aur config check karo. "
            f"(error: {exc})", ctx.secrets)
