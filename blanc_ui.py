"""Blanc local web UI — sirf standard library, sirf localhost.

Browser me Blanc se chat karne ke liye chhota sa page. Koi external
asset nahi (na CDN, na font, na image) — sab isi file ke andar hai,
taaki offline bhi chale aur halki machine par bojh na pade.

Public API:
    render_page(character_html="") -> str
    make_server(host="127.0.0.1", port=8765, agent_runner=None,
                character_path=None, history_provider=None,
                panel_provider=None, approval_broker=None)
        -> ThreadingHTTPServer
    serve(port=8765, agent_runner=None, character_path=None,
          history_provider=None, panel_provider=None, approval_broker=None)
    ApprovalBroker — UI se Allow/Mat karo poochhne ke liye.

agent_runner ek callable hai: runner(text) purana style, ya
runner(text, mode) naya style (mode: normal/dev/cyber/research/
writing/trade). Dono chalte hain. Agar None ho to page chalega lekin
reply me API key setup samjhaya jayega.

history_provider: callable() -> [{"role": ..., "content": ...}, ...]
    Page khulte hi purani chat dikh jati hai (refresh par bhi).
panel_provider: callable() -> {"goals": [...], "reminders": [...]}
    Sidebar me goals/reminders dikhte hain.
approval_broker: ApprovalBroker. Sensitive kaam se pehle
    broker.request(description) calling thread ko rokta hai; page par
    Allow/Mat karo buttons aate hain. ApprovalGate ke approver ki
    jagah broker.request seedha lag sakta hai.
"""

import html
import inspect
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

_NO_RUNNER_REPLY = (
    "Abhi main jawab nahi de sakta, kyunki API key setup nahi hua hai. "
    "Apni API key .env file me daalo aur Blanc ko agent_runner ke saath "
    "dobara start karo — phir main chat kar paunga."
)

MODES = ("normal", "dev", "cyber", "research", "writing", "trade")


class ApprovalBroker:
    """UI approval ka pul: ek thread poochhta hai, browser jawab deta hai.

    request(description, timeout=120) -> bool
        Calling thread ko rok kar rakhta hai jab tak page par Allow ya
        Mat karo na dabey, ya timeout na ho jaye (timeout = mana, False).
        Ek samay par ek hi sawaal pending rehta hai; doosra request
        pehle ke khatam hone ka intezaar karta hai.
    pending() -> {"id": int, "description": str} ya None
    resolve(approved) -> bool (True agar koi sawaal pending tha)

    Thread-safe hai. ApprovalGate(approver=broker.request) seedha chalega.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._turn = threading.Lock()  # ek samay par ek hi pending sawaal
        self._pending = None
        self._event = None
        self._result = False
        self._counter = 0

    def request(self, description, timeout=120):
        with self._turn:
            event = threading.Event()
            with self._lock:
                self._counter += 1
                self._pending = {"id": self._counter,
                                 "description": str(description)}
                self._event = event
                self._result = False
            try:
                if event.wait(timeout):
                    return self._result
                return False  # timeout: suraksha ke liye mana hi samjho
            finally:
                with self._lock:
                    self._pending = None
                    self._event = None

    def pending(self):
        with self._lock:
            return dict(self._pending) if self._pending else None

    def resolve(self, approved):
        with self._lock:
            if self._pending is None or self._event is None:
                return False
            self._result = bool(approved)
            self._event.set()
            return True


def _call_runner(runner, message, mode):
    """runner(text) purana style aur runner(text, mode) naya, dono chalao."""
    try:
        params = list(inspect.signature(runner).parameters.values())
    except (TypeError, ValueError):
        params = None
    if params is not None:
        positional = [p for p in params
                      if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)]
        variadic = any(p.kind == p.VAR_POSITIONAL for p in params)
        if variadic or len(positional) >= 2:
            return runner(message, mode)
        return runner(message)
    try:
        return runner(message, mode)
    except TypeError:
        return runner(message)


def _character_block(character_html):
    """Character area ka HTML: diya gaya character embed, warna CSS circle."""
    if character_html:
        # srcdoc me daalne se pehle escape karo, taaki character ka HTML
        # page ka structure na tode aur quotes safe rahein.
        escaped = html.escape(character_html, quote=True)
        return (
            '<iframe class="character-frame" title="Blanc character" '
            f'srcdoc="{escaped}"></iframe>'
        )
    return (
        '<div class="character-circle" aria-label="Blanc character">'
        '<div class="eye eye-left"></div>'
        '<div class="eye eye-right"></div>'
        '<div class="mouth"></div>'
        "</div>"
    )


def render_page(character_html=""):
    """Poora chat page HTML return karo.

    character_html diya ho to wo iframe srcdoc me embed hota hai
    (escaped). Na diya ho to simple CSS circle character dikhta hai.
    Page khud /history, /panel aur /approval se data le leta hai.
    """
    character = _character_block(character_html or "")
    return f"""<!DOCTYPE html>
<html lang="hi">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Blanc</title>
<style>
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0; min-height: 100vh;
    font-family: system-ui, "Segoe UI", Arial, sans-serif;
    background: #171a26; color: #f2f3f8;
    display: flex; flex-direction: column; align-items: center;
  }}
  header {{ text-align: center; padding: 20px 16px 8px; }}
  header h1 {{ margin: 0; font-size: 34px; letter-spacing: 1px; }}
  header p {{ margin: 6px 0 0; color: #aab0c6; }}
  .character-area {{
    display: flex; justify-content: center; align-items: center;
    padding: 10px;
  }}
  .character-frame {{
    width: 220px; height: 220px; border: 0; border-radius: 24px;
    background: transparent;
  }}
  .character-circle {{
    position: relative; width: 150px; height: 150px; border-radius: 50%;
    background: radial-gradient(circle at 35% 30%, #ffffff, #cfd6f2 70%);
    box-shadow: 0 10px 30px rgba(0, 0, 0, 0.45);
    animation: bob 2.6s ease-in-out infinite;
  }}
  @keyframes bob {{
    0%, 100% {{ transform: translateY(0); }}
    50% {{ transform: translateY(-8px); }}
  }}
  .eye {{
    position: absolute; top: 58px; width: 14px; height: 20px;
    border-radius: 50%; background: #23263a;
  }}
  .eye-left {{ left: 45px; }}
  .eye-right {{ right: 45px; }}
  .mouth {{
    position: absolute; left: 50%; top: 92px; width: 44px; height: 22px;
    transform: translateX(-50%);
    border-bottom: 5px solid #23263a; border-radius: 0 0 44px 44px;
  }}
  .layout {{
    width: min(1040px, 96vw); flex: 1;
    display: flex; gap: 16px; align-items: flex-start;
    padding-bottom: 18px;
  }}
  main {{
    flex: 1; min-width: 0;
    display: flex; flex-direction: column;
  }}
  #chat {{
    flex: 1; min-height: 240px; overflow-y: auto;
    background: #202434; border: 1px solid #313650; border-radius: 16px;
    padding: 14px; display: flex; flex-direction: column; gap: 10px;
  }}
  .msg {{
    max-width: 85%; padding: 10px 13px; border-radius: 14px;
    line-height: 1.45; white-space: pre-wrap; word-wrap: break-word;
  }}
  .msg.user {{ align-self: flex-end; background: #4f6df5; color: #ffffff; }}
  .msg.blanc {{ align-self: flex-start; background: #2b3049; }}
  .msg.system {{ align-self: center; background: transparent; color: #aab0c6; }}
  .typing {{
    align-self: flex-start; color: #aab0c6; padding: 4px 10px;
    font-style: italic;
  }}
  .typing-dots span {{ animation: blink 1.2s infinite; }}
  .typing-dots span:nth-child(2) {{ animation-delay: 0.2s; }}
  .typing-dots span:nth-child(3) {{ animation-delay: 0.4s; }}
  @keyframes blink {{
    0%, 80%, 100% {{ opacity: 0.2; }}
    40% {{ opacity: 1; }}
  }}
  form {{ display: flex; gap: 10px; margin-top: 12px; }}
  #mode {{
    padding: 13px 10px; font-size: 15px;
    border-radius: 12px; border: 1px solid #313650;
    background: #202434; color: #f2f3f8; outline: none; cursor: pointer;
  }}
  #message {{
    flex: 1; min-width: 0; padding: 13px 15px; font-size: 16px;
    border-radius: 12px; border: 1px solid #313650;
    background: #202434; color: #f2f3f8; outline: none;
  }}
  #message:focus, #mode:focus {{ border-color: #4f6df5; }}
  #send {{
    padding: 13px 22px; font-size: 16px; font-weight: 600;
    border: 0; border-radius: 12px; cursor: pointer;
    background: #4f6df5; color: #ffffff;
  }}
  #send:disabled {{ opacity: 0.55; cursor: wait; }}
  #sidebar {{
    width: 260px; flex-shrink: 0;
    background: #202434; border: 1px solid #313650; border-radius: 16px;
    padding: 14px;
  }}
  #sidebar h2 {{ margin: 10px 0 6px; font-size: 16px; }}
  #sidebar h2:first-child {{ margin-top: 0; }}
  #sidebar ul {{ margin: 0; padding-left: 18px; color: #d6daea; }}
  #sidebar li {{ margin: 4px 0; line-height: 1.4; word-wrap: break-word; }}
  #sidebar .khaali {{ color: #aab0c6; list-style: none; margin-left: -18px; }}
  #panel-refresh {{
    margin-top: 14px; padding: 9px 16px; font-size: 14px; font-weight: 600;
    border: 0; border-radius: 10px; cursor: pointer;
    background: #2b3049; color: #f2f3f8;
  }}
  #approval {{
    margin-top: 12px; padding: 14px;
    background: #3a2f1d; border: 1px solid #8a6d2f; border-radius: 14px;
  }}
  #approval p {{ margin: 0 0 10px; line-height: 1.45; white-space: pre-wrap; }}
  #approval .approval-buttons {{ display: flex; gap: 10px; }}
  #approval-approve, #approval-deny {{
    padding: 10px 18px; font-size: 15px; font-weight: 600;
    border: 0; border-radius: 10px; cursor: pointer; color: #ffffff;
  }}
  #approval-approve {{ background: #2e9e5b; }}
  #approval-deny {{ background: #c0392b; }}
  @media (max-width: 760px) {{
    .layout {{ flex-direction: column; }}
    #sidebar {{ width: 100%; }}
    main {{ width: 100%; }}
  }}
</style>
</head>
<body>
<header>
  <h1>Blanc</h1>
  <p>Namaste Lavish! Main Blanc hu, tumhara apna local dost. Kuch bhi poochho.</p>
</header>
<div class="character-area">{character}</div>
<div class="layout">
<main>
  <div id="chat" aria-live="polite">
    <div class="msg blanc" id="greeting">Hello! Neeche apna sawaal likho aur Bhejo dabao.</div>
    <div id="typing" class="typing" hidden>Blanc soch raha hai<span class="typing-dots"><span>.</span><span>.</span><span>.</span></span></div>
  </div>
  <div id="approval" hidden>
    <p id="approval-text"></p>
    <div class="approval-buttons">
      <button id="approval-approve" type="button">Allow karo</button>
      <button id="approval-deny" type="button">Mat karo</button>
    </div>
  </div>
  <form id="chat-form">
    <select id="mode" aria-label="Mode chuno">
      <option value="normal" selected>Normal</option>
      <option value="dev">Dev (coding)</option>
      <option value="cyber">Cyber (security)</option>
      <option value="research">Research</option>
      <option value="writing">Writing</option>
      <option value="trade">Trade</option>
    </select>
    <input id="message" type="text" placeholder="Yahan likho..." autocomplete="off">
    <button id="send" type="submit">Bhejo</button>
  </form>
</main>
<aside id="sidebar">
  <h2>Mere Goals</h2>
  <ul id="goals"><li class="khaali">Abhi kuch nahi hai.</li></ul>
  <h2>Reminders</h2>
  <ul id="reminders"><li class="khaali">Abhi kuch nahi hai.</li></ul>
  <button id="panel-refresh" type="button">Refresh karo</button>
</aside>
</div>
<script>
  const chat = document.getElementById("chat");
  const form = document.getElementById("chat-form");
  const input = document.getElementById("message");
  const sendBtn = document.getElementById("send");
  const modeSelect = document.getElementById("mode");
  const typing = document.getElementById("typing");
  const approvalBox = document.getElementById("approval");
  const approvalText = document.getElementById("approval-text");

  function addMsg(text, who) {{
    const div = document.createElement("div");
    div.className = "msg " + who;
    div.textContent = text;
    chat.insertBefore(div, typing);
    chat.scrollTop = chat.scrollHeight;
    return div;
  }}

  function whoFor(role) {{
    if (role === "user") return "user";
    if (role === "system") return "system";
    return "blanc";
  }}

  async function loadHistory() {{
    try {{
      const res = await fetch("/history");
      const data = await res.json();
      const items = Array.isArray(data) ? data : (data.history || []);
      if (items.length) {{
        const greeting = document.getElementById("greeting");
        if (greeting) greeting.remove();
        items.forEach((item) => addMsg(item.content || "", whoFor(item.role)));
      }}
    }} catch (err) {{ /* history na mile to page phir bhi chalega */ }}
  }}

  function itemText(item) {{
    if (typeof item === "string") return item;
    if (item && typeof item === "object") {{
      let text = item.title || item.text || item.name || item.description
        || JSON.stringify(item);
      if (item.due) text += " — " + item.due;
      return text;
    }}
    return String(item);
  }}

  function renderList(elementId, items) {{
    const ul = document.getElementById(elementId);
    ul.textContent = "";
    if (!items || !items.length) {{
      const li = document.createElement("li");
      li.className = "khaali";
      li.textContent = "Abhi kuch nahi hai.";
      ul.appendChild(li);
      return;
    }}
    items.forEach((item) => {{
      const li = document.createElement("li");
      li.textContent = itemText(item);
      ul.appendChild(li);
    }});
  }}

  async function loadPanel() {{
    try {{
      const res = await fetch("/panel");
      const data = await res.json();
      renderList("goals", data.goals || []);
      renderList("reminders", data.reminders || []);
    }} catch (err) {{ /* panel na mile to purana hi dikhta rahega */ }}
  }}

  async function pollApproval() {{
    try {{
      const res = await fetch("/approval");
      const data = await res.json();
      if (data.pending) {{
        approvalText.textContent =
          "Blanc ye sensitive kaam karna chahta hai:\\n" + data.pending.description
          + "\\nAllow karu?";
        approvalBox.hidden = false;
      }} else {{
        approvalBox.hidden = true;
      }}
    }} catch (err) {{ /* server band ho to chup raho */ }}
  }}

  async function resolveApproval(approved) {{
    approvalBox.hidden = true;
    try {{
      await fetch("/approval", {{
        method: "POST",
        headers: {{"Content-Type": "application/json"}},
        body: JSON.stringify({{approved: approved}})
      }});
    }} catch (err) {{ /* jawab na pahunche to timeout par mana ho jayega */ }}
    pollApproval();
  }}

  document.getElementById("approval-approve")
    .addEventListener("click", () => resolveApproval(true));
  document.getElementById("approval-deny")
    .addEventListener("click", () => resolveApproval(false));
  document.getElementById("panel-refresh")
    .addEventListener("click", loadPanel);

  form.addEventListener("submit", async (event) => {{
    event.preventDefault();
    const message = input.value.trim();
    if (!message) return;
    addMsg(message, "user");
    input.value = "";
    sendBtn.disabled = true;
    typing.hidden = false;
    chat.scrollTop = chat.scrollHeight;
    try {{
      const res = await fetch("/chat", {{
        method: "POST",
        headers: {{"Content-Type": "application/json"}},
        body: JSON.stringify({{message: message, mode: modeSelect.value}})
      }});
      const data = await res.json();
      addMsg(data.reply || "Kuch gadbad ho gayi, dobara try karo.", "blanc");
    }} catch (err) {{
      addMsg("Server se baat nahi ho payi. Blanc chal raha hai ya nahi, check karo.", "blanc");
    }} finally {{
      typing.hidden = true;
      sendBtn.disabled = false;
      input.focus();
      loadPanel();
    }}
  }});

  loadHistory();
  loadPanel();
  pollApproval();
  setInterval(pollApproval, 1500);
  input.focus();
</script>
</body>
</html>
"""


def _read_character(character_path):
    """Character HTML file padho; na mile to "" (CSS circle chalega)."""
    if not character_path:
        return ""
    try:
        return Path(character_path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""


def _normalise_history(raw):
    items = []
    for item in raw or []:
        if isinstance(item, dict) and item.get("content"):
            items.append({"role": str(item.get("role", "assistant")),
                          "content": str(item["content"])})
    return items


def _json_safe(item):
    try:
        json.dumps(item)
        return item
    except (TypeError, ValueError):
        return str(item)


def _normalise_panel(raw):
    raw = raw if isinstance(raw, dict) else {}
    return {
        "goals": [_json_safe(item) for item in (raw.get("goals") or [])],
        "reminders": [_json_safe(item) for item in (raw.get("reminders") or [])],
    }


def make_server(host="127.0.0.1", port=8765, agent_runner=None,
                character_path=None, history_provider=None,
                panel_provider=None, approval_broker=None):
    """HTTP server bana kar return karo (caller serve_forever chalaye).

    Routes:
        GET  /          -> chat page
        GET  /health    -> {"status": "ok", "agent": "Blanc"}
        GET  /history   -> {"history": [{"role": ..., "content": ...}]}
        GET  /panel     -> {"goals": [...], "reminders": [...]}
        GET  /approval  -> {"pending": {"id": n, "description": ...} | null}
        POST /chat      -> {"message": "...", "mode": "normal"}
                           lekar {"reply": "..."}
        POST /approval  -> {"approved": true/false} lekar {"ok": bool}
        baaki sab       -> 404

    agent_runner: callable(text) ya callable(text, mode) -> str.
    history_provider / panel_provider / approval_broker optional hain;
    na diye hon to unke endpoints khaali jawab dete hain, page chalta hai.
    port=0 doge to OS khaali port chunta hai (tests ke liye); asal port
    server.server_address[1] se milega.
    """

    class BlancHandler(BaseHTTPRequestHandler):
        server_version = "BlancUI"

        def log_message(self, format, *args):
            # Console saaf rakho — har request ka log nahi chahiye.
            pass

        def _send_json(self, status, payload):
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _read_json(self):
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = 0
            raw = self.rfile.read(length) if length > 0 else b""
            if not raw:
                return {}
            data = json.loads(raw.decode("utf-8"))
            return data if isinstance(data, dict) else {}

        def do_GET(self):
            path = self.path.split("?", 1)[0]
            if path == "/":
                page = render_page(_read_character(character_path))
                body = page.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif path == "/health":
                self._send_json(200, {"status": "ok", "agent": "Blanc"})
            elif path == "/history":
                history, error = [], None
                if history_provider is not None:
                    try:
                        history = _normalise_history(history_provider())
                    except Exception as exc:
                        error = str(exc)
                payload = {"history": history}
                if error:
                    payload["error"] = error
                self._send_json(200, payload)
            elif path == "/panel":
                panel, error = {"goals": [], "reminders": []}, None
                if panel_provider is not None:
                    try:
                        panel = _normalise_panel(panel_provider())
                    except Exception as exc:
                        error = str(exc)
                if error:
                    panel["error"] = error
                self._send_json(200, panel)
            elif path == "/approval":
                pending = approval_broker.pending() if approval_broker else None
                self._send_json(200, {"pending": pending})
            else:
                self._send_json(404, {"error": "not found"})

        def do_POST(self):
            path = self.path.split("?", 1)[0]
            if path not in ("/chat", "/approval"):
                self._send_json(404, {"error": "not found"})
                return
            try:
                data = self._read_json()
            except (ValueError, UnicodeDecodeError):
                self._send_json(400, {"error": "galat JSON bheja gaya"})
                return
            if path == "/approval":
                approved = bool(data.get("approved"))
                ok = approval_broker.resolve(approved) if approval_broker else False
                self._send_json(200, {"ok": ok, "approved": approved})
                return
            message = data.get("message", "")
            if not isinstance(message, str):
                message = str(message)
            mode = data.get("mode", "normal")
            if mode not in MODES:
                mode = "normal"
            if agent_runner is None:
                self._send_json(200, {"reply": _NO_RUNNER_REPLY})
                return
            try:
                reply = _call_runner(agent_runner, message, mode)
            except Exception as exc:  # runner fail ho to page ko saaf batao
                self._send_json(
                    500,
                    {"reply": f"Blanc ko jawab banane me dikkat aayi: {exc}"},
                )
                return
            self._send_json(200, {"reply": str(reply)})

    server = ThreadingHTTPServer((host, port), BlancHandler)
    server.daemon_threads = True
    return server


def serve(port=8765, agent_runner=None, character_path=None,
          history_provider=None, panel_provider=None, approval_broker=None):
    """Blanc UI chalao aur browser me kholne ka URL batao.

    character_path na diya ho to assets/blanc-character.html (is file ke
    bagal) apne aap use hota hai, agar wo file maujood ho.
    Ctrl+C dabane par saaf band ho jata hai.
    """
    if character_path is None:
        default_character = (
            Path(__file__).resolve().parent / "assets" / "blanc-character.html"
        )
        if default_character.is_file():
            character_path = default_character
    server = make_server(
        host="127.0.0.1",
        port=port,
        agent_runner=agent_runner,
        character_path=character_path,
        history_provider=history_provider,
        panel_provider=panel_provider,
        approval_broker=approval_broker,
    )
    actual_port = server.server_address[1]
    print(f"Blanc tayyar hai! Browser me ye kholo: http://127.0.0.1:{actual_port}/")
    print("Band karne ke liye Ctrl+C dabao.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nBlanc band ho raha hai. Phir milenge, Lavish!")
    finally:
        server.server_close()
