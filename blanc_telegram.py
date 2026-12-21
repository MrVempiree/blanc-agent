#!/usr/bin/env python3
"""Blanc ka Telegram bot - phone se Blanc ko message karo, Blanc wahi jawab dega.

Sirf Python standard library (urllib long-polling). Koi pip install nahi chahiye.

Config sirf .env se aati hai (keys chat me kabhi nahi):
    TELEGRAM_BOT_TOKEN= (BotFather se mila token yahan)
    TELEGRAM_ALLOWED_USER_ID= (tumhara apna number wala id)

Security:
- Sirf TELEGRAM_ALLOWED_USER_ID wala banda hi bot use kar sakta hai.
  Baaki sab ke messages chup-chaap ignore hote hain (koi reply nahi jata,
  taaki bahar wale ko pata bhi na chale ki bot zinda hai).
- Approval gate bhi yahi se hota hai: sensitive kaam (mail/post/publish/
  payment/delete) se pehle Telegram par Approve/Deny button aayega.
  Timeout ho jaye to matlab DENY (safe side).

Parent (blanc.py) wiring - aise jodna hai:

    import blanc_telegram

    env = dict(os.environ)              # load_env() ke baad
    client = blanc_telegram.TelegramClient(env)        # shared offset ke liye
    approver = blanc_telegram.TelegramApprover(client) # ya TelegramApprover(env)
    gate = ApprovalGate(approver)       # approver callable hai: approver(desc) -> bool
    tools = Tools(DEFAULT_WORKSPACE, memory, gate, env=env)
    agent = BlancAgent(chain, tools, memory, mode=mode)
    return blanc_telegram.run_bot(agent.run, env, client=client)

Dhyaan: TelegramApprover aur run_bot ko EK HI TelegramClient dena zaroori hai,
warna dono alag-alag getUpdates offset rakhenge aur approval wala button
press gum ho sakta hai. Agar client na do to run_bot khud bana lega, lekin
tab approval ke liye wahi client approver ko bhi dena padega.

Transport injectable hai (tests ke liye): transport(method, params) -> dict
(parsed JSON). Default transport urllib se api.telegram.org ko call karta hai.
"""
import json
import time
import urllib.error
import urllib.request
import uuid

TELEGRAM_API = "https://api.telegram.org"
MAX_MESSAGE_LEN = 4096  # Telegram ki ek message ki limit

START_TEXT = (
    "Radhe Radhe bro, main Blanc hu - tumhara apna agent, ab phone par bhi.\n"
    "Bas apna kaam likh kar bhejo, main karke jawab dunga.\n"
    "Sensitive kaam (mail bhejna, post karna, delete karna) se pehle main "
    "yahi Approve/Deny button bhejunga - bina tumhari haan ke kuch nahi hoga.\n"
    "Madad ke liye /help likho."
)

HELP_TEXT = (
    "Bro, aise use karo:\n"
    "- Apna kaam seedha likho, jaise: 'workspace me ek note banao' ya "
    "'meri yaadein dikhao'.\n"
    "- /start - shuruaat wala message phir se.\n"
    "- /help - ye madad wala message.\n"
    "- /mode cyber|dev|research|writing|trade|normal - specialist mode badlo "
    "(bug bounty ke liye /mode cyber).\n"
    "- Sensitive kaam par Approve/Deny button aayega. Time par jawab na do "
    "to kaam ruk jayega (deny maan liya jayega), ghabrana mat - dobara bol dena.\n"
    "- Voice note bhej sakte ho bro - Whisper key setup ho to main sun kar "
    "jawab dunga, warna text bhejne ko bolunga. Asli live call web app ke "
    "Voice Call panel me hoti hai, Telegram par voice note hota hai.\n"
    "- Ye bot sirf tumhare liye hai, doosre logo ke message ignore hote hain."
)


def setup_message(env):
    """Config adhoori hai to Hinglish setup message, sab sahi hai to None."""
    env = env or {}
    token = str(env.get("TELEGRAM_BOT_TOKEN", "") or "").strip()
    allowed = str(env.get("TELEGRAM_ALLOWED_USER_ID", "") or "").strip()
    missing = []
    if not token:
        missing.append("TELEGRAM_BOT_TOKEN")
    if not allowed:
        missing.append("TELEGRAM_ALLOWED_USER_ID")
    elif not allowed.lstrip("-").isdigit():
        missing.append("TELEGRAM_ALLOWED_USER_ID (sirf number hona chahiye)")
    if not missing:
        return None
    return (
        "Bro, Telegram bot abhi set nahi hai. .env file me ye missing hai: "
        + ", ".join(missing)
        + "\nSetup aise karo (2 minute lagega):\n"
        "1. Telegram me @BotFather ko /newbot likho, naam do - wo ek token dega.\n"
        "2. Apna user id pata karne ke liye @userinfobot ko koi bhi message bhejo, "
        "wo tumhara id number dega.\n"
        "3. .env file me ye do line daalo (token kisi ko mat bhejna, chat me bhi nahi):\n"
        "   TELEGRAM_BOT_TOKEN= ke aage BotFather wala token\n"
        "   TELEGRAM_ALLOWED_USER_ID= ke aage tumhara number wala id\n"
        "4. Phir dobara chalao: python blanc.py --telegram\n"
        "5. Phone par apne bot ko /start bhejo, bas ho gaya."
    )


def _allowed_user_id(env):
    try:
        return int(str((env or {}).get("TELEGRAM_ALLOWED_USER_ID", "")).strip())
    except (TypeError, ValueError):
        return None


def make_default_transport(token, http_timeout=35):
    """Asli transport: urllib se api.telegram.org. Tests me fake lagta hai."""
    base = f"{TELEGRAM_API}/bot{token}"

    def transport(method, params):
        req = urllib.request.Request(
            f"{base}/{method}",
            data=json.dumps(params or {}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=http_timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))

    return transport


def split_message(text, limit=MAX_MESSAGE_LEN):
    """Lambe jawab ko Telegram ki limit ke hisaab se tukdo me todo.

    Koshish rehti hai ki newline ya space par toote, shabd beech me na kate.
    """
    text = "" if text is None else str(text)
    if not text:
        return ["(khaali jawab aaya bro)"]
    chunks = []
    while len(text) > limit:
        cut = text.rfind("\n", 0, limit)
        if cut < limit // 2:
            cut = text.rfind(" ", 0, limit)
        if cut < limit // 2:
            cut = limit
        chunks.append(text[:cut].rstrip())
        text = text[cut:].lstrip("\n ")
    if text:
        chunks.append(text)
    return chunks


class TelegramClient:
    """Bot API ka chhota sa client. Offset yahi sambhalta hai.

    run_bot aur TelegramApprover dono ko yahi ek client do, taaki approval
    ke time aaye hue aam messages gum na hon (pending queue me reh jate hain
    aur approval ke baad process hote hain).
    """

    def __init__(self, env, transport=None, download_transport=None,
                 upload_transport=None):
        env = env or {}
        self.token = str(env.get("TELEGRAM_BOT_TOKEN", "") or "").strip()
        self.allowed_user_id = _allowed_user_id(env)
        self.transport = transport or make_default_transport(self.token)
        self.download_transport = download_transport
        self.upload_transport = upload_transport
        self.offset = None
        self.pending = []  # approval ke beech aaye updates, baad me process honge

    def call(self, method, params=None):
        return self.transport(method, params or {})

    def poll_updates(self, timeout=25):
        """Ek getUpdates call. Updates ki list milti hai, offset aage badh jata hai."""
        params = {
            "timeout": int(timeout),
            "allowed_updates": ["message", "callback_query"],
        }
        if self.offset is not None:
            params["offset"] = self.offset
        data = self.call("getUpdates", params) or {}
        updates = data.get("result") or []
        for update in updates:
            uid = update.get("update_id")
            if isinstance(uid, int):
                self.offset = uid + 1
        return updates

    def send_text(self, chat_id, text, reply_markup=None):
        """Text bhejo, lamba ho to tukdo me. Aakhri message ka result deta hai."""
        result = None
        chunks = split_message(text)
        for i, chunk in enumerate(chunks):
            params = {"chat_id": chat_id, "text": chunk}
            # Buttons sirf aakhri tukde ke saath jayein.
            if reply_markup is not None and i == len(chunks) - 1:
                params["reply_markup"] = reply_markup
            result = self.call("sendMessage", params)
        return result

    def answer_callback(self, callback_id, text=""):
        try:
            self.call("answerCallbackQuery",
                      {"callback_query_id": callback_id, "text": text})
        except Exception:
            pass  # button ka spinner rukna hi kaafi hai, error par kaam na ruke

    def download_file(self, file_id):
        """Voice/audio file ke bytes lao. Return (bytes, filename)."""
        data = self.call("getFile", {"file_id": file_id}) or {}
        result = data.get("result") or {}
        file_path = str(result.get("file_path", "") or "")
        if not file_path:
            raise RuntimeError("Telegram file ka rasta nahi mila bro.")
        filename = file_path.rsplit("/", 1)[-1] or "voice.ogg"
        if self.download_transport is not None:
            return bytes(self.download_transport(file_path)), filename
        url = f"{TELEGRAM_API}/file/bot{self.token}/{file_path}"
        with urllib.request.urlopen(url, timeout=60) as resp:
            return resp.read(), filename

    def send_voice(self, chat_id, audio_bytes, filename="blanc-voice.mp3"):
        """Voice note bhejo (sendVoice, multipart)."""
        if self.upload_transport is not None:
            return self.upload_transport(
                "sendVoice", {"chat_id": chat_id}, "voice",
                filename, bytes(audio_bytes))
        boundary = "blanc-" + uuid.uuid4().hex
        body = b"".join([
            ("--%s\r\nContent-Disposition: form-data; name=\"chat_id\""
             "\r\n\r\n%s\r\n" % (boundary, chat_id)).encode(),
            ("--%s\r\nContent-Disposition: form-data; name=\"voice\"; "
             "filename=\"%s\"\r\nContent-Type: audio/mpeg\r\n\r\n"
             % (boundary, filename)).encode(),
            bytes(audio_bytes),
            ("\r\n--%s--\r\n" % boundary).encode(),
        ])
        req = urllib.request.Request(
            f"{TELEGRAM_API}/bot{self.token}/sendVoice", data=body,
            headers={"Content-Type":
                     "multipart/form-data; boundary=" + boundary},
            method="POST")
        with urllib.request.urlopen(req, timeout=60) as resp:
            return json.loads(resp.read().decode("utf-8"))


def _sender_id(update):
    """Update bhejne wale ka user id, nahi mile to None."""
    for key in ("message", "callback_query"):
        part = update.get(key) or {}
        sender = part.get("from") or {}
        if isinstance(sender.get("id"), int):
            return sender["id"]
    return None


def _is_allowed(client, update):
    return client.allowed_user_id is not None and _sender_id(update) == client.allowed_user_id


class TelegramApprover:
    """ApprovalGate ke liye approver: Telegram par Approve/Deny button.

    Usage:
        client = TelegramClient(env)
        gate = ApprovalGate(TelegramApprover(client))
        # ya gate = ApprovalGate(TelegramApprover(env).request)

    request(description) -> True sirf tab jab allowed user time ke andar
    Approve dabaye. Deny, timeout, ya koi error = False (safe side).
    """

    def __init__(self, client_or_env, transport=None, timeout_seconds=300,
                 poll_interval=0.5):
        if isinstance(client_or_env, TelegramClient):
            self.client = client_or_env
        else:
            self.client = TelegramClient(client_or_env or {}, transport=transport)
        self.timeout_seconds = timeout_seconds
        self.poll_interval = poll_interval

    def __call__(self, description):
        return self.request(description)

    def request(self, description):
        client = self.client
        problem = setup_message({
            "TELEGRAM_BOT_TOKEN": client.token,
            "TELEGRAM_ALLOWED_USER_ID": (
                "" if client.allowed_user_id is None else str(client.allowed_user_id)
            ),
        })
        if problem:
            print(problem)
            return False

        nonce = uuid.uuid4().hex[:12]
        keyboard = {"inline_keyboard": [[
            {"text": "Approve karo", "callback_data": f"blanc_approve:{nonce}"},
            {"text": "Deny karo", "callback_data": f"blanc_deny:{nonce}"},
        ]]}
        try:
            client.send_text(
                client.allowed_user_id,
                "Bro, Blanc ye sensitive kaam karna chahta hai:\n"
                f"{description}\n\n"
                "Allow karu to Approve dabao, nahi to Deny. "
                "Jawab na aaya to kaam ruk jayega.",
                reply_markup=keyboard,
            )
        except Exception as exc:
            print(f"[telegram] Approval message nahi gaya, deny maan liya: {exc}")
            return False

        deadline = time.monotonic() + self.timeout_seconds
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            try:
                updates = client.poll_updates(timeout=max(0, min(25, int(remaining))))
            except Exception as exc:
                print(f"[telegram] Approval wait me error, deny maan liya: {exc}")
                return False
            for update in updates:
                callback = update.get("callback_query")
                if not callback:
                    # Aam message hai - gum na ho, baad me process hoga.
                    client.pending.append(update)
                    continue
                data = str(callback.get("data") or "")
                if data not in (f"blanc_approve:{nonce}", f"blanc_deny:{nonce}"):
                    # Purana ya kisi aur approval ka button - ignore.
                    if _is_allowed(client, update):
                        client.answer_callback(callback.get("id"),
                                               "Ye approval purana ho gaya bro.")
                    continue
                if not _is_allowed(client, update):
                    continue  # bahar wala hai, chup-chaap ignore
                approved = data.startswith("blanc_approve:")
                client.answer_callback(
                    callback.get("id"),
                    "Approve ho gaya bro, kaam ho raha hai." if approved
                    else "Deny ho gaya bro, kaam rok diya.",
                )
                return approved
            if not updates:
                time.sleep(min(self.poll_interval, max(0, deadline - time.monotonic())))


def _run_agent(agent_runner, text):
    if callable(agent_runner):
        return agent_runner(text)
    run = getattr(agent_runner, "run", None)
    if callable(run):
        return run(text)
    raise TypeError("agent_runner callable ya .run(text) wala object hona chahiye")



def _default_voice_transcriber(env):
    """blanc_voice se Whisper transcriber, module na ho to None."""
    try:
        import blanc_voice
    except Exception:
        return None
    def transcribe(audio_bytes, filename):
        return blanc_voice.transcribe_audio(
            audio_bytes, filename=filename, env=env)
    return transcribe


def _default_voice_synthesizer(env):
    """edge-tts synthesizer; BLANC_VOICE_REPLY=0 ho to band."""
    flag = str((env or {}).get("BLANC_VOICE_REPLY", "1") or "1").strip().lower()
    if flag in ("0", "false", "no", "off", "band"):
        return None
    try:
        import blanc_voice
    except Exception:
        return None
    if not blanc_voice.edge_tts_available():
        return None
    def synthesize(text):
        return blanc_voice.synthesize_tts(text, env=env)
    return synthesize


def _handle_voice(client, agent_runner, message, chat_id,
                  voice_transcriber, voice_synthesizer):
    """Voice/audio message: suno, agent chalao, text (+ voice) jawab do."""
    media = message.get("voice") or message.get("audio") or {}
    file_id = str(media.get("file_id", "") or "")
    if not file_id:
        return
    if voice_transcriber is None:
        client.send_text(
            chat_id,
            "Bro, voice note mila par sunne ka setup nahi hai. .env me "
            "WHISPER_API_KEY daalo (ya OPENAI_API_KEY), tab tak apna kaam "
            "text me likh kar bhejo. Asli live call web app ke Voice Call "
            "panel me hoti hai.")
        return
    try:
        audio, filename = client.download_file(file_id)
        text, note = voice_transcriber(audio, filename)
    except Exception as exc:
        print(f"[telegram] Voice note error: {exc}")
        client.send_text(
            chat_id,
            "Bro, voice note sun nahi paya. Dobara bhejo ya text me likh do.")
        return
    if not text:
        client.send_text(chat_id, note or
                         "Bro, voice note samajh nahi aaya, text me likh do.")
        return
    try:
        reply = _run_agent(agent_runner, text)
    except Exception as exc:
        print(f"[telegram] Agent error: {exc}")
        reply = ("Bro, kuch gadbad ho gayi aur kaam pura nahi hua. "
                 "Thodi der me dobara bolna.")
    reply = reply if reply else "(khaali jawab aaya bro)"
    client.send_text(chat_id, reply)
    if voice_synthesizer is not None:
        try:
            audio_reply, _note = voice_synthesizer(reply)
            if audio_reply:
                client.send_voice(chat_id, audio_reply)
        except Exception as exc:
            print(f"[telegram] Voice reply nahi gaya: {exc}")


def _handle_update(client, agent_runner, update, mode_setter=None,
                   voice_transcriber=None, voice_synthesizer=None):
    """Ek update process karo. Sirf allowed user ka text message chalega."""
    if not _is_allowed(client, update):
        return  # bahar wala: koi reply nahi, kuch leak nahi
    callback = update.get("callback_query")
    if callback:
        # Approval ke bahar aaya button press = purana approval.
        client.answer_callback(callback.get("id"), "Ye approval purana ho gaya bro.")
        return
    message = update.get("message") or {}
    chat_id = (message.get("chat") or {}).get("id", client.allowed_user_id)
    if message.get("voice") or message.get("audio"):
        _handle_voice(client, agent_runner, message, chat_id,
                      voice_transcriber, voice_synthesizer)
        return
    text = str(message.get("text") or "").strip()
    if not text:
        return  # photo/sticker wagera abhi nahi samajhta
    command = text.split()[0].split("@")[0].lower()
    if command == "/start":
        client.send_text(chat_id, START_TEXT)
        return
    if command == "/help":
        client.send_text(chat_id, HELP_TEXT)
        return
    if command == "/mode":
        parts = text.split()
        new_mode = parts[1].strip().lower() if len(parts) > 1 else ""
        valid = ("normal", "dev", "cyber", "research", "writing", "trade")
        if new_mode in valid and mode_setter is not None:
            mode_setter(new_mode)
            label = "Bug Bounty (cyber)" if new_mode == "cyber" else new_mode
            client.send_text(chat_id, f"Mode badal gaya bro: {label}. Ab kaam bolo.")
        elif new_mode in valid:
            client.send_text(chat_id, "Mode badalne ka setup is bot me nahi hai bro.")
        else:
            client.send_text(chat_id, "Aise likho bro: /mode cyber (options: normal, dev, cyber, research, writing, trade)")
        return
    try:
        reply = _run_agent(agent_runner, text)
    except Exception as exc:
        print(f"[telegram] Agent error: {exc}")
        reply = ("Bro, kuch gadbad ho gayi aur kaam pura nahi hua. "
                 "Thodi der me dobara bolna, ya laptop par log dekh lena.")
    client.send_text(chat_id, reply if reply else "(khaali jawab aaya bro)")


def run_bot(agent_runner, env, transport=None, max_polls=None, client=None,
            poll_timeout=25, error_sleep=2.0, mode_setter=None,
            voice_transcriber=None, voice_synthesizer=None):
    """Telegram long-polling loop chalao. Ctrl+C par saaf band hota hai.

    agent_runner: callable(text) -> str (jaise BlancAgent.run).
    env: dict jisme TELEGRAM_BOT_TOKEN aur TELEGRAM_ALLOWED_USER_ID hon.
    max_polls: tests ke liye - itne getUpdates ke baad ruk jao. None = hamesha.
    client: shared TelegramClient (approval ke liye zaroori, upar wiring dekho).
    Return: 0 = saaf band, 1 = config missing (setup message print ho gaya).
    """
    problem = setup_message(env)
    if problem:
        print(problem)
        return 1
    if client is None:
        client = TelegramClient(env, transport=transport)
    if voice_transcriber is None:
        voice_transcriber = _default_voice_transcriber(env)
    if voice_synthesizer is None:
        voice_synthesizer = _default_voice_synthesizer(env)

    print("Blanc Telegram bot chal raha hai bro. Phone se apne bot ko message karo.")
    print("Band karne ke liye Ctrl+C dabao.")
    polls = 0
    try:
        while max_polls is None or polls < max_polls:
            try:
                updates = client.poll_updates(timeout=poll_timeout)
            except Exception as exc:
                polls += 1
                print(f"[telegram] Network/API error, dobara try kar raha hu: {exc}")
                if error_sleep:
                    time.sleep(error_sleep)
                continue
            polls += 1
            for update in updates:
                _handle_update(client, agent_runner, update, mode_setter=mode_setter,
                           voice_transcriber=voice_transcriber,
                           voice_synthesizer=voice_synthesizer)
            # Approval ke beech aaye messages ab process karo (gum na hon).
            while client.pending:
                _handle_update(client, agent_runner, client.pending.pop(0), mode_setter=mode_setter,
                               voice_transcriber=voice_transcriber,
                               voice_synthesizer=voice_synthesizer)
    except KeyboardInterrupt:
        print("\nRadhe Radhe bro, Telegram bot band ho gaya.")
    return 0
