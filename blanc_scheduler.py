"""Blanc scheduler: reminders, recurring tasks, watch tasks, Windows toast."""
import hashlib
import sqlite3
import subprocess
import sys
import threading
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

_INTERVALS = {"hourly": timedelta(hours=1), "daily": timedelta(days=1), "weekly": timedelta(weeks=1)}


def parse_due(text):
    if text is None:
        return None
    if isinstance(text, datetime):
        return text
    s = str(text).strip()
    if not s:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            pass
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        # Drop tzinfo for naive comparisons elsewhere
        return dt.replace(tzinfo=None) if dt.tzinfo else dt
    except ValueError:
        return None


def next_recurrence(due_dt, recurrence, now):
    if not recurrence:
        return due_dt
    interval = _INTERVALS.get(str(recurrence).lower())
    if interval is None:
        return due_dt
    nxt = due_dt
    # Advance at least one interval, then until strictly after now
    nxt = nxt + interval
    while nxt <= now:
        nxt += interval
    return nxt


def _default_fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Blanc"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        return resp.read().decode("utf-8", "ignore")


def _default_notify(title, message):
    print(f"{title}: {message}")
    windows_toast(title, message)


class Scheduler:
    def __init__(self, db_path, notify=None, fetch=None):
        self.db_path = str(db_path)
        self.notify = notify or _default_notify
        self.fetch = fetch or _default_fetch
        self._stop = threading.Event()
        self._thread = None
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        with self._conn() as c:
            c.execute("""CREATE TABLE IF NOT EXISTS scheduled_tasks(
                id INTEGER PRIMARY KEY AUTOINCREMENT, text TEXT, due TEXT,
                recurrence TEXT, kind TEXT, payload TEXT, done INTEGER, last_run TEXT)""")
            c.execute("""CREATE TABLE IF NOT EXISTS watch_tasks(
                id INTEGER PRIMARY KEY AUTOINCREMENT, url TEXT, keyword TEXT,
                last_seen TEXT, active INTEGER)""")

    def _conn(self):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def add_task(self, text, due, recurrence="", kind="reminder", payload=""):
        dt = parse_due(due)
        due_str = dt.isoformat() if dt else str(due)
        with self._conn() as c:
            cur = c.execute(
                "INSERT INTO scheduled_tasks(text,due,recurrence,kind,payload,done,last_run) VALUES(?,?,?,?,?,0,'')",
                (text, due_str, recurrence or "", kind, payload or ""))
            return cur.lastrowid

    def list_tasks(self, include_done=False):
        q = "SELECT * FROM scheduled_tasks"
        if not include_done:
            q += " WHERE done=0"
        q += " ORDER BY id"
        with self._conn() as c:
            return [dict(r) for r in c.execute(q).fetchall()]

    def add_watch(self, url, keyword=""):
        with self._conn() as c:
            cur = c.execute("INSERT INTO watch_tasks(url,keyword,last_seen,active) VALUES(?,?,?,1)",
                            (url, keyword or "", ""))
            return cur.lastrowid

    def list_watches(self):
        with self._conn() as c:
            return [dict(r) for r in c.execute("SELECT * FROM watch_tasks ORDER BY id").fetchall()]

    def check_once(self, now=None):
        now = now or datetime.now()
        fired = []
        for task in self.list_tasks(include_done=False):
            due_dt = parse_due(task["due"])
            if due_dt is None or due_dt > now:
                continue
            msg = task["text"]
            try:
                self.notify("Blanc reminder", msg)
            except Exception:
                pass
            fired.append(f"{task['kind']}: {msg}")
            with self._conn() as c:
                if task["recurrence"]:
                    nxt = next_recurrence(due_dt, task["recurrence"], now)
                    c.execute("UPDATE scheduled_tasks SET due=?, last_run=? WHERE id=?",
                              (nxt.isoformat(), now.isoformat(), task["id"]))
                else:
                    c.execute("UPDATE scheduled_tasks SET done=1, last_run=? WHERE id=?",
                              (now.isoformat(), task["id"]))
        for w in self.list_watches():
            if not w.get("active", 1):
                continue
            try:
                content = self.fetch(w["url"])
            except Exception:
                continue
            if content is None:
                continue
            content = str(content)
            if w["keyword"]:
                if w["keyword"].lower() in content.lower() and w["last_seen"] != "found":
                    msg = f"Watch: '{w['keyword']}' found at {w['url']}"
                    try:
                        self.notify("Blanc watch", msg)
                    except Exception:
                        pass
                    fired.append(msg)
                    with self._conn() as c:
                        c.execute("UPDATE watch_tasks SET last_seen='found' WHERE id=?", (w["id"],))
                elif w["keyword"].lower() not in content.lower() and w["last_seen"] == "found":
                    with self._conn() as c:
                        c.execute("UPDATE watch_tasks SET last_seen='' WHERE id=?", (w["id"],))
            else:
                h = hashlib.sha256(content.encode("utf-8", "ignore")).hexdigest()
                if w["last_seen"] and w["last_seen"] != h:
                    msg = f"Watch: page changed at {w['url']}"
                    try:
                        self.notify("Blanc watch", msg)
                    except Exception:
                        pass
                    fired.append(msg)
                if w["last_seen"] != h:
                    with self._conn() as c:
                        c.execute("UPDATE watch_tasks SET last_seen=? WHERE id=?", (h, w["id"]))
        return fired

    def start(self, interval_seconds=30):
        if self._thread and self._thread.is_alive():
            return self._thread
        self._stop.clear()
        def loop():
            while not self._stop.is_set():
                try:
                    self.check_once()
                except Exception:
                    pass
                self._stop.wait(interval_seconds)
        self._thread = threading.Thread(target=loop, daemon=True, name="blanc-scheduler")
        self._thread.start()
        return self._thread

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)
            self._thread = None


def windows_toast(title, message):
    if not sys.platform.startswith("win"):
        return False
    try:
        def esc(s):
            return str(s).replace("'", "''").replace('"', '`"')
        ps = (
            "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null; "
            "$template = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent("
            "[Windows.UI.Notifications.ToastTemplateType]::ToastText02); "
            f"$template.GetElementsByTagName('text')[0].AppendChild($template.CreateTextNode('{esc(title)}')) | Out-Null; "
            f"$template.GetElementsByTagName('text')[1].AppendChild($template.CreateTextNode('{esc(message)}')) | Out-Null; "
            "$toast = [Windows.UI.Notifications.ToastNotification]::new($template); "
            "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('Blanc').Show($toast)"
        )
        subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                       timeout=10, capture_output=True, check=False)
        return True
    except Exception:
        return False


def write_autostart_bat(path, python_exe, script_path):
    import ntpath
    script_dir = ntpath.dirname(str(script_path)) or "."
    lines = [
        "@echo off",
        "REM Blanc auto-start file.",
        "REM How to set up auto-start at login with Task Scheduler:",
        "REM 1. Open 'Task Scheduler' from Windows search.",
        "REM 2. Click 'Create Basic Task' on the right and name it Blanc.",
        "REM 3. For the trigger, choose 'When I log on'.",
        "REM 4. For the action, choose 'Start a program' and enter the path to this .bat file.",
        "REM 5. Click Finish. Blanc will now start automatically at every login.",
        "REM To turn this off, disable or delete the Blanc task in Task Scheduler.",
        f'cd /d "{script_dir}"',
        f'"{python_exe}" "{script_path}"',
        "",
    ]
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("\r\n".join(lines), encoding="utf-8")
    return str(p)
