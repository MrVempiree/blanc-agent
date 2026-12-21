#!/usr/bin/env python3
"""Blanc ka WhatsApp module - sirf official WhatsApp Business Cloud API.

Sirf Python standard library. Koi pip install nahi chahiye, Windows 8GB par
aram se chalega.

IMPORTANT: Ye sirf Meta ke official WhatsApp Business Cloud API (Graph API)
ke liye hai. Personal number par unofficial automation (jaise WhatsApp Web
scraping / baileys type cheezein) bilkul nahi hai aur kabhi add bhi mat
karna - usse number ban ho sakta hai.

Config sirf .env se aati hai (token chat/code me kabhi nahi):
    WHATSAPP_TOKEN=              Meta app ka access token (secret)
    WHATSAPP_PHONE_NUMBER_ID=    WhatsApp Business number ki id
    WHATSAPP_VERIFY_TOKEN=       Webhook verify ke liye tumhara khud ka
                                 chuna hua secret shabd (Meta dashboard me
                                 bhi yahi likhna hai)
    WHATSAPP_ALLOWED_NUMBERS=    Sirf in numbers ke message chalenge,
                                 comma se alag, country code ke saath
                                 (jaise 919876543210)
    WHATSAPP_APP_SECRET=         (optional) Meta app secret - set ho to
                                 webhook signature check hoga
    WHATSAPP_API_VERSION=        (optional) default v21.0

Parent (blanc.py) wiring - aise jodna hai:

    import blanc_whatsapp

    env = dict(os.environ)                       # load_env() ke baad
    msg = blanc_whatsapp.setup_message(env)
    if msg:
        print(msg)                               # config adhoori hai
    else:
        client = blanc_whatsapp.WhatsAppClient(env)
        approver_holder = {}                     # approver yahan rakho
        bot = blanc_whatsapp.WhatsAppBot(
            agent_runner, env, client=client,
            approver_holder=approver_holder)
        approver = blanc_whatsapp.WhatsAppApprover(
            client, "919876543210")              # tumhara apna number
        approver_holder["approver"] = approver
        # ApprovalGate ko approver.request do: approver.request(desc) -> bool

    Webhook server (parent ka kaam):
    - GET webhook: blanc_whatsapp.verify_webhook(params, env) -> challenge
      mile to wahi plain text me wapas bhejo, None mile to 403.
    - POST webhook: raw body bytes + "X-Hub-Signature-256" header ke saath
      bot.handle_payload(payload_dict, raw_body=body, signature=header)

handle_payload ka result: {"ok": bool, "handled": int, "blocked": int,
"replies": [bheje gaye reply text, ...]}. handled = kitne message process
hue, blocked = allowlist se bahar wale kitne ignore hue (unko koi reply
nahi jata, taaki bahar wale ko pata hi na chale ki bot zinda hai).

Transport injectable hai (tests ke liye):
    transport(url, headers_dict, data_bytes) -> dict (parsed JSON)
Default transport urllib se graph.facebook.com ko POST karta hai.
Token kabhi print/log nahi hota.
"""
import hashlib
import hmac
import inspect
import json
import re
import threading
import urllib.error
import urllib.request

GRAPH_API = "https://graph.facebook.com"
DEFAULT_API_VERSION = "v21.0"
MAX_MESSAGE_LEN = 4000  # isse lamba reply tod kar bhejte hain

REQUIRED_ENV = (
    "WHATSAPP_TOKEN",
    "WHATSAPP_PHONE_NUMBER_ID",
    "WHATSAPP_VERIFY_TOKEN",
    "WHATSAPP_ALLOWED_NUMBERS",
)

MODES = ("cyber", "dev", "research", "writing", "trade", "normal")

HELP_TEXT = (
    "Bro, aise use karo:\n"
    "- Apna kaam seedha likh kar bhejo, main karke jawab dunga.\n"
    "- /mode cyber|dev|research|writing|trade|normal - mode badlo.\n"
    "- /mode - abhi kaunsa mode hai, ye dekho.\n"
    "- /help - ye madad wala message.\n"
    "- Voice note bhej sakte ho bro - Whisper key setup ho to sun kar "
    "jawab dunga, warna text bhejne ko bolunga. Asli live call web app ke "
    "Voice Call panel me hoti hai, WhatsApp par voice note hota hai.\n"
    "- Sensitive kaam (mail/post/delete) se pehle main yahi poochunga: "
    "Allow karu? haan/na me jawab do. Time par jawab na do to kaam ruk "
    "jayega (mana maan liya jayega)."
)

_YES_WORDS = {"haan", "han", "ha", "yes", "allow", "approve", "approved"}
_NO_WORDS = {"na", "nahi", "nahin", "no", "mana", "deny", "denied", "reject"}


def _get(env, key, default=""):
    if not env:
        return default
    value = env.get(key, default)
    if value is None:
        return default
    return str(value).strip()


def setup_message(env):
    """Config adhoori hai to Hinglish setup guide, sab sahi hai to None."""
    env = env or {}
    missing = [key for key in REQUIRED_ENV if not _get(env, key)]
    allowed = _get(env, "WHATSAPP_ALLOWED_NUMBERS")
    if allowed and not any(ch.isdigit() for ch in allowed):
        missing.append("WHATSAPP_ALLOWED_NUMBERS (sahi number likho, "
                       "country code ke saath)")
    if not missing:
        return None
    lines = [
        "Bro, WhatsApp setup adhoora hai. Ye cheezein .env me missing hain:",
    ]
    for key in missing:
        lines.append("  - " + key)
    lines += [
        "",
        "Setup aise karo (sirf official WhatsApp Business Cloud API):",
        "1. developers.facebook.com par Meta app banao, WhatsApp product add karo.",
        "2. Wahan se access token aur phone number id milegi - .env me "
        "WHATSAPP_TOKEN aur WHATSAPP_PHONE_NUMBER_ID me daalo.",
        "3. WHATSAPP_VERIFY_TOKEN me apna khud ka ek secret shabd chuno, "
        "webhook setup ke time Meta dashboard me bhi wahi likhna hai.",
        "4. WHATSAPP_ALLOWED_NUMBERS me sirf apna number likho country code "
        "ke saath (jaise 919876543210). Sirf isi number ke message chalenge.",
        "5. (Optional par behtar) WHATSAPP_APP_SECRET me Meta app secret "
        "daalo, taaki nakli webhook message pakde jayein.",
        "6. (Optional) WHATSAPP_API_VERSION, default v21.0 hai.",
        "",
        "Dhyaan: token kabhi chat me mat bhejo, sirf .env me rakho. "
        "Personal number par unofficial automation bilkul nahi chalega.",
    ]
    return "\n".join(lines)


def verify_webhook(params, env):
    """Meta webhook GET verify. Sahi ho to challenge string, warna None."""
    params = params or {}
    if str(params.get("hub.mode", "")) != "subscribe":
        return None
    expected = _get(env, "WHATSAPP_VERIFY_TOKEN")
    given = str(params.get("hub.verify_token", "") or "")
    if not expected or not given:
        return None
    if not hmac.compare_digest(given, expected):
        return None
    challenge = params.get("hub.challenge")
    if challenge is None:
        return None
    return str(challenge)


def verify_signature(body, header, app_secret):
    """X-Hub-Signature-256 check: 'sha256=<hmac hex>'.

    Agar app_secret configured hi nahi hai to True milta hai - matlab
    signature check band hai. Isiliye WHATSAPP_APP_SECRET set karna behtar
    hai, warna koi bhi nakli webhook bhej sakta hai (allowlist phir bhi
    bachayegi, par signature wali suraksha nahi milegi).
    """
    secret = str(app_secret or "").strip()
    if not secret:
        return True
    if not header:
        return False
    header = str(header).strip()
    if not header.startswith("sha256="):
        return False
    if isinstance(body, str):
        body = body.encode("utf-8")
    body = body or b""
    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(header, "sha256=" + digest)


def parse_messages(payload):
    """Webhook payload se text messages nikalo.

    Result: [{"from": number, "text": body, "id": message id,
              "name": bhejne wale ka naam ya ""}, ...]
    Sirf text type wale message aate hain, baaki (image/audio/status)
    chup-chaap chhod diye jate hain.
    """
    out = []
    if not isinstance(payload, dict):
        return out
    for entry in payload.get("entry") or []:
        if not isinstance(entry, dict):
            continue
        for change in entry.get("changes") or []:
            if not isinstance(change, dict):
                continue
            value = change.get("value") or {}
            if not isinstance(value, dict):
                continue
            names = {}
            for contact in value.get("contacts") or []:
                if not isinstance(contact, dict):
                    continue
                wa_id = str(contact.get("wa_id", "") or "")
                profile = contact.get("profile") or {}
                if wa_id and isinstance(profile, dict):
                    names[wa_id] = str(profile.get("name", "") or "")
            for message in value.get("messages") or []:
                if not isinstance(message, dict):
                    continue
                if message.get("type") != "text":
                    continue
                text_obj = message.get("text") or {}
                if not isinstance(text_obj, dict):
                    continue
                body = text_obj.get("body")
                if body is None:
                    continue
                sender = str(message.get("from", "") or "")
                out.append({
                    "from": sender,
                    "text": str(body),
                    "id": str(message.get("id", "") or ""),
                    "name": names.get(sender, ""),
                })
    return out



def parse_audio_messages(payload):
    """Webhook payload se audio/voice messages nikalo.

    Result: [{"from", "media_id", "mime_type", "id", "name"}, ...]
    """
    out = []
    if not isinstance(payload, dict):
        return out
    for entry in payload.get("entry") or []:
        if not isinstance(entry, dict):
            continue
        for change in entry.get("changes") or []:
            if not isinstance(change, dict):
                continue
            value = change.get("value") or {}
            if not isinstance(value, dict):
                continue
            names = {}
            for contact in value.get("contacts") or []:
                if not isinstance(contact, dict):
                    continue
                wa_id = str(contact.get("wa_id", "") or "")
                profile = contact.get("profile") or {}
                if wa_id and isinstance(profile, dict):
                    names[wa_id] = str(profile.get("name", "") or "")
            for message in value.get("messages") or []:
                if not isinstance(message, dict):
                    continue
                if message.get("type") not in ("audio", "voice"):
                    continue
                audio = message.get("audio") or message.get("voice") or {}
                if not isinstance(audio, dict):
                    continue
                media_id = str(audio.get("id", "") or "")
                if not media_id:
                    continue
                sender = str(message.get("from", "") or "")
                out.append({
                    "from": sender,
                    "media_id": media_id,
                    "mime_type": str(audio.get("mime_type", "") or "audio/ogg"),
                    "id": str(message.get("id", "") or ""),
                    "name": names.get(sender, ""),
                })
    return out


def normalize_number(number):
    """Number ko sirf digits me badlo: +91 98765-43210 -> 919876543210."""
    return re.sub(r"\D", "", str(number or ""))


def is_allowed(number, env):
    """Number WHATSAPP_ALLOWED_NUMBERS wali allowlist me hai ya nahi."""
    candidate = normalize_number(number)
    if not candidate:
        return False
    raw = _get(env, "WHATSAPP_ALLOWED_NUMBERS")
    for part in raw.split(","):
        if normalize_number(part) and normalize_number(part) == candidate:
            return True
    return False


class WhatsAppClient:
    """Official Graph API se WhatsApp text message bhejne wala client."""

    def __init__(self, env, transport=None, get_transport=None,
                 upload_transport=None):
        self._env = env or {}
        self._token = _get(env, "WHATSAPP_TOKEN")
        self._phone_number_id = _get(env, "WHATSAPP_PHONE_NUMBER_ID")
        self._version = (_get(env, "WHATSAPP_API_VERSION")
                         or DEFAULT_API_VERSION).strip("/")
        self._transport = transport or self._default_transport
        self._get_transport = get_transport
        self._upload_transport = upload_transport

    def __repr__(self):
        # Token kabhi dikhana nahi hai.
        return "WhatsAppClient(phone_number_id=%r, version=%r)" % (
            self._phone_number_id, self._version)

    def send_text(self, to, text):
        """Ek text message bhejo. Graph API ka JSON dict wapas milta hai."""
        if not self._token or not self._phone_number_id:
            raise RuntimeError(
                "Bro, WhatsApp config adhoori hai - .env me WHATSAPP_TOKEN "
                "aur WHATSAPP_PHONE_NUMBER_ID pehle daalo.")
        url = "%s/%s/%s/messages" % (
            GRAPH_API, self._version, self._phone_number_id)
        payload = {
            "messaging_product": "whatsapp",
            "to": normalize_number(to),
            "type": "text",
            "text": {"body": str(text), "preview_url": False},
        }
        headers = {
            "Authorization": "Bearer " + self._token,
            "Content-Type": "application/json",
        }
        data = json.dumps(payload).encode("utf-8")
        result = self._transport(url, headers, data)
        return result if isinstance(result, dict) else {}

    def _auth_headers(self):
        return {"Authorization": "Bearer " + self._token}

    def download_media(self, media_id):
        """Media id se audio bytes lao. Return (bytes, mime_type)."""
        if not self._token:
            raise RuntimeError(
                "Bro, WhatsApp config adhoori hai - .env me WHATSAPP_TOKEN "
                "pehle daalo.")
        meta_url = "%s/%s/%s" % (GRAPH_API, self._version, media_id)
        if self._get_transport is not None:
            meta = self._get_transport(meta_url, self._auth_headers())
            if isinstance(meta, (bytes, bytearray)):
                return bytes(meta), "audio/ogg"
            media_url = str((meta or {}).get("url", "") or "")
            mime = str((meta or {}).get("mime_type", "") or "audio/ogg")
            if not media_url:
                raise RuntimeError("WhatsApp media ka link nahi mila bro.")
            audio = self._get_transport(media_url, self._auth_headers())
            return bytes(audio), mime
        meta = self._default_get_json(meta_url, self._auth_headers())
        media_url = str(meta.get("url", "") or "")
        mime = str(meta.get("mime_type", "") or "audio/ogg")
        if not media_url:
            raise RuntimeError("WhatsApp media ka link nahi mila bro.")
        request = urllib.request.Request(
            media_url, headers=self._auth_headers(), method="GET")
        with urllib.request.urlopen(request, timeout=60) as response:
            return response.read(), mime

    @staticmethod
    def _default_get_json(url, headers):
        request = urllib.request.Request(url, headers=headers, method="GET")
        with urllib.request.urlopen(request, timeout=30) as response:
            raw = response.read()
        if not raw:
            return {}
        try:
            parsed = json.loads(raw.decode("utf-8", "replace"))
        except ValueError:
            return {}
        return parsed if isinstance(parsed, dict) else {}

    def upload_media(self, audio_bytes, filename="blanc-voice.mp3",
                     mime_type="audio/mpeg"):
        """Audio upload karke media id lao."""
        if not self._token or not self._phone_number_id:
            raise RuntimeError(
                "Bro, WhatsApp config adhoori hai - .env me WHATSAPP_TOKEN "
                "aur WHATSAPP_PHONE_NUMBER_ID pehle daalo.")
        url = "%s/%s/%s/media" % (
            GRAPH_API, self._version, self._phone_number_id)
        if self._upload_transport is not None:
            result = self._upload_transport(
                url, self._auth_headers(), bytes(audio_bytes),
                filename, mime_type)
        else:
            import uuid as _uuid
            boundary = "blanc-" + _uuid.uuid4().hex
            body = b"".join([
                ("--%s\r\nContent-Disposition: form-data; "
                 "name=\"messaging_product\"\r\n\r\nwhatsapp\r\n"
                 % boundary).encode(),
                ("--%s\r\nContent-Disposition: form-data; name=\"file\"; "
                 "filename=\"%s\"\r\nContent-Type: %s\r\n\r\n"
                 % (boundary, filename, mime_type)).encode(),
                bytes(audio_bytes),
                ("\r\n--%s--\r\n" % boundary).encode(),
            ])
            headers = dict(self._auth_headers())
            headers["Content-Type"] = (
                "multipart/form-data; boundary=" + boundary)
            result = self._transport(url, headers, body)
        media_id = str((result or {}).get("id", "") or "")
        if not media_id:
            raise RuntimeError("WhatsApp media upload nahi hua bro.")
        return media_id

    def send_audio(self, to, media_id):
        """Upload hue audio ko voice note ki tarah bhejo."""
        if not self._token or not self._phone_number_id:
            raise RuntimeError(
                "Bro, WhatsApp config adhoori hai - .env me WHATSAPP_TOKEN "
                "aur WHATSAPP_PHONE_NUMBER_ID pehle daalo.")
        url = "%s/%s/%s/messages" % (
            GRAPH_API, self._version, self._phone_number_id)
        payload = {
            "messaging_product": "whatsapp",
            "to": normalize_number(to),
            "type": "audio",
            "audio": {"id": str(media_id)},
        }
        headers = {
            "Authorization": "Bearer " + self._token,
            "Content-Type": "application/json",
        }
        data = json.dumps(payload).encode("utf-8")
        result = self._transport(url, headers, data)
        return result if isinstance(result, dict) else {}

    @staticmethod
    def _default_transport(url, headers, data):
        request = urllib.request.Request(
            url, data=data, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                raw = response.read()
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            try:
                parsed = json.loads(raw.decode("utf-8", "replace"))
            except (ValueError, UnicodeDecodeError):
                parsed = {}
            error = {}
            if isinstance(parsed, dict):
                error = parsed.get("error") or {}
            message = ""
            if isinstance(error, dict):
                message = str(error.get("message", "") or "")
            # Token error message me kabhi nahi jata.
            raise RuntimeError(
                "WhatsApp API ne mana kiya (HTTP %s)%s" % (
                    exc.code, (": " + message) if message else ""))
        if not raw:
            return {}
        try:
            parsed = json.loads(raw.decode("utf-8", "replace"))
        except ValueError:
            return {}
        return parsed if isinstance(parsed, dict) else {}


def parse_yes_no(text):
    """'haan' type jawab True, 'na' type False, samajh na aaye to None."""
    cleaned = re.sub(r"[^a-zA-Z ]", " ", str(text or "").lower()).split()
    if not cleaned:
        return None
    first = cleaned[0]
    if first in _YES_WORDS:
        return True
    if first in _NO_WORDS:
        return False
    return None


class WhatsAppApprover:
    """Sensitive kaam se pehle WhatsApp par haan/na poochne wala gate.

    request(description) message bhej kar jawab ka wait karta hai.
    Jawab bot ke handle_payload se resolve(text) hokar aata hai.
    Timeout ho jaye to False (mana) - safe side hamesha.
    """

    def __init__(self, client, to_number, timeout=120):
        self.client = client
        self.to_number = to_number
        self.timeout = timeout
        self.pending = False
        self._event = threading.Event()
        self._result = False
        self._lock = threading.Lock()

    def is_pending(self):
        return self.pending

    def request(self, description):
        """Allow poochho aur jawab ka wait karo. True = haan, False = na/timeout."""
        with self._lock:
            self._result = False
            self._event.clear()
            self.pending = True
        try:
            self.client.send_text(
                self.to_number,
                "Bro, ek sensitive kaam hai:\n%s\n"
                "Allow karu? haan/na me jawab do" % str(description))
        except Exception:
            with self._lock:
                self.pending = False
            return False
        got = self._event.wait(self.timeout)
        with self._lock:
            self.pending = False
            result = self._result if got else False
        return bool(result)

    def resolve(self, text):
        """Aaya hua jawab parse karo. True/False mile to gate khulta hai,
        samajh na aaye to None (gate abhi bhi wait karega)."""
        answer = parse_yes_no(text)
        if answer is None:
            return None
        with self._lock:
            self._result = answer
        self._event.set()
        return answer



def _default_voice_transcriber(env):
    try:
        import blanc_voice
    except Exception:
        return None
    def transcribe(audio_bytes, filename):
        return blanc_voice.transcribe_audio(
            audio_bytes, filename=filename, env=env)
    return transcribe


def _default_voice_synthesizer(env):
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


class WhatsAppBot:
    """Webhook payload ko agent tak le jane wala bot.

    agent_runner(text, mode) ya agent_runner(text) - dono chalenge.
    approver_holder: dict {"approver": approver}, list [approver], ya
    aisi cheez jisme .approver ho. Approver baad me bhi jod sakte ho,
    isiliye holder rakha hai. Seedha bot.approver = approver bhi chalega.
    """

    def __init__(self, agent_runner, env, client=None, approver_holder=None,
                 voice_transcriber=None, voice_synthesizer=None):
        self.agent_runner = agent_runner
        self.env = env or {}
        self.mode = "normal"
        self.approver = None
        self.approver_holder = approver_holder
        self.voice_transcriber = (
            voice_transcriber if voice_transcriber is not None
            else _default_voice_transcriber(self.env))
        self.voice_synthesizer = (
            voice_synthesizer if voice_synthesizer is not None
            else _default_voice_synthesizer(self.env))
        if client is not None:
            self.client = client
        elif setup_message(self.env) is None:
            self.client = WhatsAppClient(self.env)
        else:
            self.client = None

    def _get_approver(self):
        holder = self.approver_holder
        approver = None
        if isinstance(holder, dict):
            approver = holder.get("approver")
        elif isinstance(holder, (list, tuple)):
            approver = holder[0] if holder else None
        elif holder is not None:
            approver = getattr(holder, "approver", None)
            if approver is None and hasattr(holder, "resolve"):
                approver = holder
        return approver or self.approver

    def _send(self, to, text, replies, errors):
        """Reply ko 4000 char ke tukdo me bhejo, replies me note karo."""
        text = str(text)
        chunks = [text[i:i + MAX_MESSAGE_LEN]
                  for i in range(0, len(text), MAX_MESSAGE_LEN)] or [""]
        for chunk in chunks:
            replies.append(chunk)
            if self.client is not None:
                try:
                    self.client.send_text(to, chunk)
                except Exception as exc:
                    errors.append(str(exc))

    def _run_agent(self, text):
        runner = self.agent_runner
        try:
            params = list(inspect.signature(runner).parameters.values())
            positional = [p for p in params if p.kind in (
                inspect.Parameter.POSITIONAL_ONLY,
                inspect.Parameter.POSITIONAL_OR_KEYWORD)]
            has_varargs = any(p.kind == inspect.Parameter.VAR_POSITIONAL
                              for p in params)
            if has_varargs or len(positional) >= 2:
                return runner(text, self.mode)
            return runner(text)
        except (TypeError, ValueError):
            # Signature samajh na aaye to pehle 2-arg try karo.
            try:
                return runner(text, self.mode)
            except TypeError:
                return runner(text)

    def _handle_audio(self, message, replies, errors):
        """Ek voice note: suno, agent chalao, text (+ voice) jawab do.

        Return True agar message handled hua (allowlist check caller karta
        hai), warna False.
        """
        sender = message["from"]
        if self.voice_transcriber is None or self.client is None:
            self._send(
                sender,
                "Bro, voice note mila par sunne ka setup nahi hai. .env me "
                "WHISPER_API_KEY daalo (ya OPENAI_API_KEY), tab tak apna "
                "kaam text me likh kar bhejo. Asli live call web app ke "
                "Voice Call panel me hoti hai.",
                replies, errors)
            return True
        try:
            audio, mime = self.client.download_media(message["media_id"])
            ext = "ogg" if "ogg" in (mime or "") else "mp3"
            text, note = self.voice_transcriber(audio, "voice." + ext)
        except Exception as exc:
            errors.append(str(exc))
            self._send(sender,
                       "Bro, voice note sun nahi paya. Dobara bhejo ya "
                       "text me likh do.", replies, errors)
            return True
        if not text:
            self._send(sender, note or
                       "Bro, voice note samajh nahi aaya, text me likh do.",
                       replies, errors)
            return True
        approver = self._get_approver()
        if approver is not None and getattr(approver, "pending", False):
            answer = approver.resolve(text)
            if answer is not None:
                self._send(sender,
                           "Theek hai bro, allow kar diya." if answer
                           else "Theek hai bro, mana kar diya, kaam nahi hoga.",
                           replies, errors)
                return True
        try:
            reply = self._run_agent(text)
        except Exception as exc:
            reply = ("Bro, kuch gadbad ho gayi: %s\n"
                     "Dobara try karo, ya /help likho." % exc)
        if reply is None or str(reply).strip() == "":
            reply = "Bro, jawab khali aaya. Dobara bol kar bhejo."
        self._send(sender, str(reply), replies, errors)
        if self.voice_synthesizer is not None:
            try:
                audio_reply, _note = self.voice_synthesizer(str(reply))
                if audio_reply:
                    media_id = self.client.upload_media(audio_reply)
                    self.client.send_audio(sender, media_id)
            except Exception as exc:
                errors.append(str(exc))
        return True

    def handle_payload(self, payload, raw_body=None, signature=None):
        """Ek webhook POST payload process karo.

        Result: {"ok", "handled" (int), "blocked" (int),
                 "replies" [bheje gaye text], "errors" [...]}
        Signature galat ho to ok=False aur kuch process nahi hota.
        """
        app_secret = _get(self.env, "WHATSAPP_APP_SECRET")
        if app_secret:
            if raw_body is None or not verify_signature(
                    raw_body, signature, app_secret):
                return {
                    "ok": False,
                    "error": "Bro, webhook signature sahi nahi hai, "
                             "message ignore kar diya.",
                    "handled": 0,
                    "blocked": 0,
                    "replies": [],
                    "errors": [],
                }
        replies = []
        errors = []
        handled = 0
        blocked = 0
        for message in parse_messages(payload):
            sender = message["from"]
            text = message["text"]
            if not is_allowed(sender, self.env):
                # Bahar wala: koi reply nahi, chup-chaap ignore.
                blocked += 1
                continue
            approver = self._get_approver()
            if approver is not None and getattr(approver, "pending", False):
                answer = approver.resolve(text)
                if answer is not None:
                    if answer:
                        self._send(sender,
                                   "Theek hai bro, allow kar diya.",
                                   replies, errors)
                    else:
                        self._send(sender,
                                   "Theek hai bro, mana kar diya, "
                                   "kaam nahi hoga.",
                                   replies, errors)
                    handled += 1
                    continue
            stripped = text.strip()
            lowered = stripped.lower()
            if lowered == "/help":
                self._send(sender, HELP_TEXT, replies, errors)
                handled += 1
                continue
            if lowered == "/mode":
                self._send(
                    sender,
                    "Bro, abhi mode '%s' hai. Badalna hai to likho: "
                    "/mode cyber|dev|research|writing|trade|normal"
                    % self.mode,
                    replies, errors)
                handled += 1
                continue
            if lowered.startswith("/mode "):
                wanted = lowered.split(None, 1)[1].strip()
                if wanted in MODES:
                    self.mode = wanted
                    self._send(sender,
                               "Ho gaya bro, mode '%s' set kar diya." % wanted,
                               replies, errors)
                else:
                    self._send(
                        sender,
                        "Bro, '%s' mode nahi hai. Inme se chuno: "
                        "cyber, dev, research, writing, trade, normal."
                        % wanted,
                        replies, errors)
                handled += 1
                continue
            try:
                reply = self._run_agent(text)
            except Exception as exc:
                reply = ("Bro, kuch gadbad ho gayi: %s\n"
                         "Dobara try karo, ya /help likho." % exc)
            if reply is None or str(reply).strip() == "":
                reply = "Bro, jawab khali aaya. Dobara likh kar bhejo."
            self._send(sender, str(reply), replies, errors)
            handled += 1
        for message in parse_audio_messages(payload):
            if not is_allowed(message["from"], self.env):
                blocked += 1
                continue
            if self._handle_audio(message, replies, errors):
                handled += 1
        return {
            "ok": True,
            "handled": handled,
            "blocked": blocked,
            "replies": replies,
            "errors": errors,
        }
