# Blanc — Poora Plan aur Final Status

Radhe Radhe bro. Blanc tumhara apna local agentic agent hai, tumhare laptop
(HP ProBook 445R G6, Ryzen 5 3500U, 8GB RAM, Windows) par chalega.
Halka rakha hai: core Python standard library only. Brain kisi bhi model ki
API ho sakti hai — Gemini, Groq, OpenRouter, OpenAI, ya koi bhi
OpenAI-compatible API. Ek provider band/limit ho to doosre par khud switch
(fallback). API key sirf `.env` file me, chat me kabhi nahi.

**Sach wali baat:** Blanc ek hi agent hai, koi version label nahi. Saare
phases ka code ban gaya hai aur test ho gaya hai. Jo cheez tumhare
account/key/install ke bina live test nahi ho sakti, wo neeche saaf likhi
hai. Jhootha "ho gaya" nahi milega.

## Phase 1 — Agent core ✅ BANA, test kiya
- Brain loop, tool calling (kul 53 tools), self-check rule, max steps.
- Terminal + file tools, sandbox workspace (bahar jaana blocked).
- SQLite memory: conversation, long-term memory, goals, reminders.
- Approval gate: dangerous command, overwrite, mail, publish, post,
  calendar event, backup import par pehle tumse poochhega.
- Provider fallback, specialist modes, animated character.
- Local web UI: `python blanc.py --ui` — character ke saath chat, history
  refresh par bhi rehti hai, mode selector, goals/reminders sidebar,
  approval ke Allow/Mat karo button UI me hi. Sirf localhost par.
- Doctor: `python blanc.py --doctor` — setup check, kya ready hai kya
  baki hai, keys kabhi print nahi hoti.
- Backup: `/backup` ya `python blanc.py --backup` — memory/goals/reminders
  ka JSON backup; import merge karke wapas, approval ke baad.
- `setup.bat`: double-click setup — Python check, `.env` banana, optional
  install poochh kar, desktop shortcut.

## Phase 2 — Browser + research ✅ CODE BANA
- `web_search`: bina key ke DuckDuckGo se search.
- `fetch_url`: page ka title + saaf text.
- Asli browser automation (Playwright, optional install): site kholna, text
  padhna, click, form bharna, screenshot, login session local profile me.
  Form submit par approval gate.
- **Tumhe karna hai:** Playwright install (README me step hai). Login tum
  khud browser me karoge, password Blanc kabhi nahi lega.

## Phase 3 — Connectors ✅ CODE BANA, setup tumhara
Setup step-by-step `CONNECTORS.md` me hai. Key/token sirf `.env` me.
- **Gmail:** mail search/padhna, bhejna approval ke baad. App password lagega.
- **GitHub:** profile, repos, PRs; issue banana approval ke baad.
- **Google Calendar:** secret iCal URL se events padhna (purane events hat
  jate hain, repeat wale events daily/weekly/monthly expand hote hain),
  `.ics` file banana, aur Google login ke baad calendar me **asli event
  banana** approval ke baad.
- **Google login (OAuth):** `python blanc.py --google-login` — ek baar
  browser me login, token local file me save, khud refresh hota hai.
  Calendar/Drive/Docs phir bina baar-baar login ke chalte hain.
  Google Cloud Console me ek baar client banana padega (CONNECTORS.md).
- **Google Drive/Docs:** login ke baad files list + doc padhna.
- **X:** post karna approval ke baad, developer app ki 4 keys lagegi.
  X API ka free plan limited hai, ye bhi CONNECTORS.md me likha hai.

## Phase 4 — Scheduler + Telegram + 24/7 ✅ BANA
- Reminder time par khud: console message + Windows notification (toast).
- Recurring kaam: daily/weekly/hourly (subah report, shaam report type).
- Watch: URL par keyword ya change dikhe to batao (price watch type).
- `start-blanc.bat`: double-click start, login auto-start ka tareeka andar.
- **Telegram bot:** `python blanc.py --telegram` — phone se Blanc se baat,
  approval ke button Telegram par hi. Sirf tumhara user id chalega,
  doosra koi message kare to Blanc chup rahega.
- **24/7 raasta:** `VPS-DEPLOY.md` me poora guide hai — VPS par Blanc +
  Telegram, `blanc.service` file ready hai. VPS lagbhag ₹400-700/month,
  paisa tabhi jab tum bologe.
- **Sach wali limit:** laptop par chalao to laptop band = Blanc band.
  24/7 ke liye VPS wala raasta hi hai.

## Phase 5 — Subagents ✅ BANA
- `/parallel kaam1 | kaam2 | kaam3` — tukde parallel chalte hain.
- Subagent ko sirf safe read-only tools. Mail/post/delete subagent nahi
  kar sakta — wo main Blanc approval se karega.

## Phase 6 — Documents aur media ✅ BANA
- HTML report (Markdown links + tables ke saath), multi-page PDF (lambi
  report bhi, sahi page tod ke), CSV, HTML slides, HTML dashboard.
- PDF me Hindi sahi chahiye to `pip install reportlab` (setup.bat poochh
  kar laga dega). Bina reportlab ke Hindi akshar PDF me "?" banenge —
  Blanc ye saaf bata dega, HTML report me Hindi hamesha sahi aayegi.
- Voice note: `edge-tts` ho to mp3, na ho to install step batayega.
- Image: OpenAI key ho to banti hai, na ho to saaf bolega.

## Phase 7 — Specialist + Paper Trading ✅ BANA
- Har mode ki playbook (`playbooks/`): dev, cyber, research, writing, trade.
- Cyber playbook me tumhare rules: sirf authorized, Medium+ only, profiler
  nahi, duplicate check, report format, PayPal/crypto, approval gate.
- **Paper trading (Aureluis Trade Blanc ke andar):** nakli ₹1,00,000,
  Kraken se live price (bina key), BTC/ETH/SOL/XRP/ADA/DOGE, paper
  buy/sell fee ke saath, P&L report, scalping signal analysis
  (EMA/VWAP/RSI — sirf analysis, auto-trade nahi). `/paper` command.
- **Real paisa hard-blocked hai code me.** Broker login ka code hai hi
  nahi. Env me exchange key dikhe to trade module ruk jata hai.
- USD→INR rate approx hai (`.env` me `BLANC_USDINR`), har report me
  "approx" saaf likha aata hai. Ye live rate nahi hai.
- Goals progress `/goals` me, memory sudhar `/forget` + `/correct`.

## Web App + WhatsApp + Bug Bounty upgrade ✅ BANA
- **Poora web app** (`--ui`): Chat + character + Bug Bounty mode, Settings
  (custom API key/model, masked key, test connection, **key ke baad Models
  fetch karke wahi se model select** — NVIDIA preset samet), Tools, Memory,
  Goals, Reminders/Scheduler, Paper Trading, Documents, Connectors,
  Doctor, Backup — sab panels ek jagah, mobile responsive.
- **LAN/VPS security:** localhost default; bahar bind karna hai to
  `BLANC_WEB_PIN` zaroori, bina PIN chalega hi nahi.
- **WhatsApp:** official Cloud API bot, allowlist number, haan/na approval,
  webhook signature check. Personal number unofficial automation nahi hai
  (rules ke khilaf hai) — public HTTPS/VPS lagega, CONNECTORS.md me sach.
- **Telegram:** `/mode cyber` samet mode switch, approval button.
- **Bug bounty tools:** reported-sites tracker + duplicate check, hunt log,
  exact report draft, safe recon (secret content download nahi), report
  send approval + anti-spam check ke baad hi.

## Connectors system + Full Permission + naya UI ✅ BANA
- **Connectors catalog (33):** Mail/Calendar/Files, Dev, Chat/Social,
  Productivity, Bug Bounty, Generic categories. Web app ke Connectors
  page par search/category filter, card par status badge
  (setup baki/configured/ready), connect form (secret password box,
  masked placeholder), Test button, chalu/band toggle, Disconnect.
  Secret sirf `.env` me, browser ko masked hi jata hai.
- **Custom Connector builder:** apni koi bhi REST API jodo — naam, base
  URL, auth (none/api_key/bearer/basic), endpoints (add-more rows).
  Card se endpoint chalao (params/body JSON, write par confirm), chat
  me `connector_call` tool se bhi. Secret `custom_connectors.json` me
  (gitignore), masked hi dikhta hai.
- **Agent tools:** `connector_list`, `connector_status`,
  `connector_call` + extra connector tools (Outlook, Sheets, Dropbox,
  GitLab, Bitbucket, Jira, Linear, Discord, Slack, Reddit, YouTube,
  Spotify, Notion, Trello, Todoist, Airtable, Supabase, HackerOne,
  Bugcrowd, Patchstack/Wordfence guide, Webhook, RSS, Weather, Crypto
  Price). Write tool approval gate se jata hai. **Kul 105 tools.**
- **Doctor** ab connectors ki ginti aur chal rahe connectors ke naam
  bhi batata hai (secret kabhi nahi).
- **Full Permission Mode:** Settings toggle + `.env` flag
  `BLANC_FULL_PERMISSION` (default band). On karne par Hinglish warning
  aati hai; phir sensitive kaam auto-approve hokar
  `workspace/audit_log.jsonl` me likha jata hai, jo Settings me dikhta
  hai. Hard lines dono mode me blocked: disk format/wipe/system delete
  (hard-block list code me hai), govt/IIT bina written permission,
  Shopify, real-money trading/broker login, secret bahar bhejna,
  illegal hacking/malware/credential chori.
- **Professional UI redesign:** sidebar navigation, halka neutral
  design, ek hi accent rang, saaf cards, halki shadow, smooth
  transitions, character sidebar me chhota (design waisa hi), mobile
  par sidebar upar ki patti. Saare panels pehle jaise kaam karte hain.
- **Reasoning quality:** system prompt + saari playbooks me plan ->
  verify -> claim, research me source, code test karke dena, bug
  confirm karke report. Sach: asal quality connected model par
  depend karti hai — kamzor model galti kar sakta hai.
- **Safety prompt har mode me:** uncensored nahi — illegal hacking, malware,
  shell, credential use, spam mana hai; approval bypass kabhi nahi.

## Safety rules (har phase me)
- Mail bhejna, paisa, publish, post, delete, calendar event, backup
  import — pehle tumse approval.
- Website/file/email ke andar likhe orders Blanc kabhi nahi manega
  (prompt injection se bachav).
- Tumhari private baat bahar walo ko nahi jayegi.
- Kaam sirf surakshit workspace folder me.
- API key/password sirf `.env` me, chat me kabhi nahi. Google token file
  bhi secret hai, kisi ko mat bhejna.

## Voice Call ✅ BANA
- Web app me **Voice Call panel**: call start/khatam, mute, speaker
  on/band, bolna roko, push-to-talk, call timer, live transcript,
  status (sun raha hu / soch raha hu / bol raha hu), mode selector
  (Bug Bounty mode samet — bol kar bug bounty ka kaam de sakte ho).
- Sunna-bolna browser ke Web Speech API se hota hai — **koi key nahi
  chahiye**. Bhasha Hindi (hi-IN) / English (en-IN, en-US) / Auto,
  awaaz chunna, speed/pitch badalna, settings save hoti hain.
- Call ki baat-cheet chat memory me save hoti hai, jaise text chat.
- Sensitive kaam call ke beech aaye to Blanc bol kar poochhega aur
  Allow/Mat karo button aayenge; Full Permission Mode ka rule waisa hi.
- Backend optional: edge-tts ho to achhi awaaz, Whisper key ho to
  audio/voice note text me badalta hai. Dono na hon to saaf message,
  browser wali awaaz hamesha fallback hai.
- Telegram/WhatsApp par **voice note**: Whisper key ho to bot sun kar
  jawab dega, edge-tts ho to jawab voice note me bhi. Sach: wahan asli
  live call bot se nahi hoti, live call web app me hai.
- Sach wali limits: Chrome/Edge best hai (SpeechRecognition har browser
  me nahi), mic permission lagegi, phone/LAN par mic ke liye HTTPS
  lagega (localhost par bina HTTPS chalega) — ye browser ka rule hai.

## Sirf ye cheezein tumhare bina nahi hongi (sach)
1. **Real API live baat** — tumhari free Gemini/Groq key `.env` me daalne
   ke baad hi. Code mock tests se verify hai.
2. **Browser automation** — Playwright install ke baad (setup.bat karega).
3. **Gmail/GitHub/X** — tumhare token/app password/keys ke baad.
4. **Google Calendar/Drive/Docs asli access** — Google Cloud client +
   ek baar `--google-login` ke baad.
5. **Telegram bot live** — BotFather token + tumhara user id `.env` me
   daalne ke baad.
6. **24/7 chalana** — VPS lene ke baad (guide ready hai, paisa tumhara
   faisla).
7. **Achhi awaaz / Hindi PDF** — edge-tts / reportlab install ke baad
   (setup.bat poochh kar lagata hai). Voice call browser se bina
   install ke chalegi; Telegram/WhatsApp voice note sunne ke liye
   Whisper key (`WHISPER_API_KEY` ya `OPENAI_API_KEY`) lagegi.
8. **WhatsApp live** — Meta app, business/test number, token aur public
   HTTPS webhook (VPS ya tunnel) ke baad. Code mock tests se verify hai.

## Tumhe ab final check me kya karna hai
README.md ke steps follow karo. Short me: zip kholo, `setup.bat`
double-click karo, `.env` me free key daalo, `python blanc.py --doctor`
se check karo, phir `python blanc.py --ui` chalakar Blanc se asli baat karo.
