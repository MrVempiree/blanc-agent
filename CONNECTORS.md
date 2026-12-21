# Blanc Connectors Setup Guide

Lavish, ye guide Blanc ko tumhare accounts aur APIs se jodne ke liye hai —
Gmail, GitHub, Calendar se lekar Notion, Slack, HackerOne tak, aur apni
khud ki API (Custom Connector) bhi. Har step saaf likha hai, ek-ek karke
follow karo.

## Sabse aasan raasta: web app ka Connectors page

1. `python blanc.py --ui` chalao, browser me Blanc kholo.
2. Left side se **Connectors** panel kholo. Search box me naam likho ya
   category chuno — har connector ka card dikhega.
3. Card par status badge hoga: **setup baki hai** / **configured hai** /
   **ready hai**. Fields bharo aur **Connect karo** dabao.
4. Phir **Test karo** dabao — connection sach me chalta hai ya nahi,
   wahi pata chalega.
5. Secret hamesha masked dikhega (`****last4`). Poora secret browser me
   kabhi wapas nahi aata — wo sirf tumhari local `.env` file me save
   hota hai. Secret wala box khaali chhoda to purana secret hi rahega.
6. **Chalu rakho** toggle se connector band/chalu kar sakte ho bina
   secret mitaye. **Disconnect karo** se saved secret `.env` se hat
   jata hai.
7. Neeche **Custom Connector builder** hai — jo service list me nahi
   hai, uski API wahan se jod do (step-by-step neeche diya hai).

Blanc chat me bhi connectors use karta hai: pehle `connector_list` /
`connector_status` se dekhta hai kya connected hai, phir sahi tool
chalata hai. Koi connector connected na ho to Blanc tumhe Connectors
page par jaane ko bolega — secret chat me kabhi nahi mangega. Write
wala kaam (bhejna, banana, badalna) approval ke baad hi hota hai,
jab tak tum khud Full Permission Mode on na karo (Settings panel me
hai, warning ke saath — usme bhi hard lines blocked rehti hain).

## Sabse pehle: .env file ka niyam

- Saari keys sirf `.env` file me rakho. Code me kabhi key mat likho.
- `.env` file kisi ko mat bhejo, GitHub par upload mat karo.
- `.env` Blanc ke folder me banti hai, kuch is tarah:

```text
GMAIL_ADDRESS=tumhara@gmail.com
GMAIL_APP_PASSWORD=xxxx xxxx xxxx xxxx
GITHUB_TOKEN=ghp_...
GITHUB_USERNAME=MrVempiree
GOOGLE_CALENDAR_ICS_URL=https://calendar.google.com/calendar/ical/.../basic.ics
X_API_KEY=...
X_API_SECRET=...
X_ACCESS_TOKEN=...
X_ACCESS_SECRET=...
```

- Jo connector setup nahi hoga, Blanc jhoothi success nahi bolega — wo saaf
  bolega ki kya missing hai.
- Mail bhejna, GitHub issue banana, X par post karna aur browser me submit
  karna — ye sab pehle tumse approval maangenge. Approval nahi diya to kuch
  bahar nahi jayega.

---

## 1. Gmail — App Password banana

Blanc Gmail padh sakta hai (IMAP se) aur approval ke baad mail bhej sakta hai
(SMTP se). Iske liye tumhara normal Gmail password nahi chalega — Google
"App Password" maangta hai.

Steps:

1. Browser me `myaccount.google.com` kholo aur apne Gmail se login karo.
2. Left side me **Security** par jao.
3. **2-Step Verification** on karo (agar pehle se on nahi hai). Ye zaroori hai —
   bina iske App Password banta hi nahi.
4. Phir browser me seedha ye page kholo: `myaccount.google.com/apppasswords`
5. App ka naam likho, jaise `Blanc`, aur **Create** dabao.
6. Google 16 aksharon ka password dikhayega (4-4 ke group me). Use copy karo.
7. `.env` me rakho:

```text
GMAIL_ADDRESS=tumhara@gmail.com
GMAIL_APP_PASSWORD=abcd efgh ijkl mnop
```

Dhyan do:

- Ye App Password sirf Blanc ke liye hai. Kabhi lage ki leak ho gaya, to usi
  page se delete karke naya bana lo — tumhara asal Gmail password safe rahega.
- Mail padhna bina approval ke hoga (sirf padhna hai), mail bhejne se pehle
  Blanc hamesha approval maangega.

---

## 2. GitHub — Token banana

Blanc tumhari profile, repos aur PRs padh sakta hai, aur approval ke baad
issue bana sakta hai.

Steps:

1. `github.com` par login karo.
2. Upar right corner me apni photo par click karo, phir **Settings**.
3. Left side sabse neeche **Developer settings** par jao.
4. **Personal access tokens** > **Tokens (classic)** > **Generate new token
   (classic)**.
5. Naam likho, jaise `Blanc`. Expiry apni marzi se rakho (90 din theek hai —
   khatam ho to naya banana padega).
6. Permissions (scopes) me ye tick karo:
   - `repo` — repos aur issues ke liye
   - `read:user` — profile ke liye
7. **Generate token** dabao aur token copy karo. Ye sirf ek baar dikhta hai.
8. `.env` me rakho:

```text
GITHUB_TOKEN=ghp_xxxxxxxxxxxxxxxxxxxx
GITHUB_USERNAME=MrVempiree
```

Dhyan do:

- Token jiske paas hoga wo tumhare GitHub par kaam kar sakta hai. Sirf `.env`
  me rakho, kahin post mat karo.
- Issue banane se pehle Blanc approval maangega.

---

## 3. Google Calendar — Secret ICS URL kahan milega

Blanc calendar ke events padh sakta hai. Iske liye "secret address in iCal
format" chahiye — ye ek khaas private link hota hai.

Steps:

1. Computer par `calendar.google.com` kholo.
2. Upar right me gear icon (Settings) > **Settings**.
3. Left side me **Settings for my calendars** ke neeche apna calendar chuno.
4. Page ko neeche scroll karo — **Integrate calendar** wala hissa milega.
5. Wahan **Secret address in iCal format** likha hoga. Us link ko copy karo.
   Link kuch aisa dikhega:
   `https://calendar.google.com/calendar/ical/tumhara%40gmail.com/private-xxxx/basic.ics`
6. `.env` me rakho:

```text
GOOGLE_CALENDAR_ICS_URL=https://calendar.google.com/calendar/ical/.../basic.ics
```

Dhyan do — sach baat:

- Ye "secret" link hai. Jiske paas ye link hoga, wo tumhara pura calendar padh
  sakega. Kisi ko mat bhejo.
- ICS se sirf **padhna** hota hai (purane events apne aap hat jate hain,
  repeat wale events aage ke dinon tak dikhte hain). Calendar me naya event
  **likhna** hai to neeche wala Google login setup karo — phir Blanc
  approval ke baad asli event bana dega.
- Tab tak Blanc tumhare liye `.ics` file bana sakta hai. Use Google Calendar
  me **Settings > Import & export > Import** se daal sakte ho.

---

## 4. Google login — Calendar event banana + Drive/Docs

Ek baar ye setup kar do, phir Blanc Google Calendar me asli event bana
sakega (approval ke baad) aur Drive/Docs padh sakega. Token khud refresh
hota hai, baar-baar login nahi lagega.

Steps:

1. `console.cloud.google.com` kholo, ek naya project banao (naam: `Blanc`).
2. **APIs & Services > Library** me jaakar ye teen API enable karo:
   **Google Calendar API**, **Google Drive API**, **Google Docs API**.
3. **APIs & Services > OAuth consent screen** me app ka naam `Blanc` rakho,
   apna email test user me add karo.
4. **APIs & Services > Credentials > Create credentials > OAuth client ID**
   banao (type: **Desktop app**). Client ID aur Client Secret milega.
5. `.env` me ye do line daalo (secret kisi ko mat bhejna):

```text
GOOGLE_CLIENT_ID=tumhara-client-id
GOOGLE_CLIENT_SECRET=tumhara-client-secret
```

6. Terminal me chalao:

```text
python blanc.py --google-login
```

Browser khulega, apne Google account se login karke Allow karo. Blanc token
ko `google_token.json` file me save kar lega — **ye file bhi secret hai**,
kisi ko mat bhejna, GitHub par mat daalna.

7. Bas ho gaya. Ab Blanc se bolo "kal 2 baje calendar event banao" — wo
   pehle approval mangega, phir asli event banayega. Drive files aur
   Google Doc bhi padh sakega.

Dhyan do:

- Bina is setup ke bhi Calendar ICS se padhna aur `.ics` file banana
  chalta hai (upar wala hissa).
- Token file plain JSON hai. Laptop kisi aur ke haath lage to Google
  account settings se Blanc ka access hata sakte ho.

---

## 5. X (Twitter) — Developer keys

Blanc approval ke baad X par post kar sakta hai. Iske liye chaar keys chahiye.

Steps:

1. `developer.x.com` par jao aur apne X account se login karo.
2. Developer account ke liye apply karo (free tier post karne ke liye kaafi
   hai, lekin X ke niyam badalte rehte hain — wahan jo likha ho wahi sach hai).
3. Ek **Project** aur uske andar ek **App** banao.
4. App ki settings me **User authentication settings** kholo aur permission
   **Read and write** chuno. Ye sabse zaroori step hai — sirf "Read" raha to
   post kabhi nahi hoga.
5. App ke **Keys and tokens** hisse me ye banao/copy karo:
   - API Key aur API Key Secret
   - Access Token aur Access Token Secret
6. Dhyan do: agar permission "Read and write" karne se **pehle** Access Token
   bana liya tha, to permission badalne ke baad Access Token **dobara banao**,
   warna purana token sirf padhne wala hi rahega.
7. `.env` me rakho:

```text
X_API_KEY=...
X_API_SECRET=...
X_ACCESS_TOKEN=...
X_ACCESS_SECRET=...
```

Dhyan do:

- Chaaro keys kisi ko mat do — jiske paas hongi wo tumhare account se post kar
  sakega.
- Har post se pehle Blanc tumse approval maangega aur post ka text dikhayega.

---

## 6. Browser automation — Playwright install karna

Web search aur page padhna bina kuch install kiye chalta hai. Lekin asal
browser kholna, click karna, form bharna — iske liye Playwright chahiye.

Steps (apne laptop ke terminal/command prompt me):

```text
pip install playwright
playwright install chromium
```

- Pehli command Playwright library lagati hai.
- Dusri command Chromium browser download karti hai (thoda samay aur internet
  lagega, ek hi baar hota hai).

Dhyan do:

- Blanc ek alag browser profile folder use karta hai, taaki tum ek baar kisi
  site par login karo to session yaad rahe. Ye profile folder bhi private
  rakho — isme login cookies hoti hain.
- Form submit karne ya final button dabane se pehle Blanc approval maangega.
- Playwright installed na ho to Blanc error nahi dega — saaf install
  instructions dega, aur web search phir bhi chalta rahega.

---

## 7. Telegram bot — phone se Blanc

Poora guide `VPS-DEPLOY.md` me hai. Short me: Telegram me @BotFather se
bot banao, token aur apna user id `.env` me daalo
(`TELEGRAM_BOT_TOKEN`, `TELEGRAM_ALLOWED_USER_ID`), phir
`python blanc.py --telegram` chalao. Sirf tumhara id chalega. Laptop band
ho to bot band — 24/7 ke liye VPS wala hissa usi guide me hai.
**Voice note:** bot ko voice note bhej sakte ho. `.env` me
`WHISPER_API_KEY` (ya `OPENAI_API_KEY`) ho to Blanc sun kar jawab dega,
`edge-tts` install ho to jawab voice note me bhi aayega
(`BLANC_VOICE_REPLY=0` se band). Key na ho to bot text bhejne ko bolega.
Sach: Telegram par bot se asli live call nahi hoti — live call web app
ke Voice Call panel me hai.

---

## 8. WhatsApp bot — official Cloud API (sach ke saath padho)

**Pehle sach:** Tumhare personal WhatsApp number par bot chalana
(unofficial automation) WhatsApp ke rules ke khilaf hai, number ban ho
sakta hai. Isliye Blanc sirf **official WhatsApp Business Cloud API**
(Meta Graph API) use karta hai. Isme ek alag business number lagta hai
(Meta test number free milta hai shuruaat ke liye).

Steps:
1. https://developers.facebook.com par app banao, **WhatsApp** product add karo.
2. Wahan se milega: **Phone Number ID** aur **access token**.
   `.env` me daalo: `WHATSAPP_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`.
3. Ek apna **verify token** banao (koi bhi secret shabd), `.env` me
   `WHATSAPP_VERIFY_TOKEN` me daalo. App Secret bhi daalo:
   `WHATSAPP_APP_SECRET` (webhook signature check ke liye).
4. Jin numbers se Blanc ko message karna hai (tumhara number), wo
   `WHATSAPP_ALLOWED_NUMBERS=91xxxxxxxxxx` me daalo. Baaki sab ignore honge.
5. Webhook URL Meta ko chahiye **public HTTPS** par:
   `https://tumhara-domain/webhook/whatsapp`
   Laptop par ye seedha nahi hoga. Do raaste:
   - **VPS** par Blanc web app chalao + HTTPS (domain + reverse proxy), ya
   - Testing ke liye **ngrok** jaisa tunnel: `ngrok http 8765` se mila
     HTTPS URL Meta me daalo (tunnel band = webhook band, sirf test ke liye).
6. Meta app me webhook subscribe karo: messages field on karo.
7. Blanc chalao: `python blanc.py --ui` (web app hi webhook sunta hai).
8. Apne allowed number se business number par message bhejo.
   `/mode cyber` bug bounty mode, `/help` madad. Sensitive kaam par Blanc
   WhatsApp par poochhega — **haan** ya **na** me jawab do.

**Voice note:** allowed number se voice note bhej sakte ho. `.env` me
`WHISPER_API_KEY` (ya `OPENAI_API_KEY`) ho to Blanc sun kar jawab dega,
`edge-tts` install ho to jawab voice note me bhi aayega
(`BLANC_VOICE_REPLY=0` se band). Key na ho to bot text bhejne ko bolega.
Sach: WhatsApp par bot se asli live call nahi hoti — live call web app
ke Voice Call panel me hai.

Dhyan do: Meta ka free test number sirf pehle se add kiye gaye numbers ko
message bhej sakta hai. Asli business number ke liye Meta verification
lagega. Token kisi ko mat bhejo, sirf `.env` me rakho.

---

## 9. Saare connectors category ke hisaab se

Har connector Connectors page ke card se connect hota hai. Neeche sirf
summary hai — card par us connector ka setup note bhi likha aata hai.
"Tools" me wahi naam hain jo Blanc chat me asal me chala sakta hai.
Write wala tool hamesha approval mangega (Full Permission Mode on ho
to auto-approve hokar audit log me jayega).

### Mail, Calendar, Files
| Connector | Kya lagega | Blanc kya kar sakta hai |
|---|---|---|
| Gmail | Address + App Password (neeche detail) | `gmail_search`, `gmail_send` (approval) |
| Outlook (IMAP) | Address + app password | `outlook_mail_search`, `outlook_mail_send` (approval) |
| Google Calendar | Secret ICS URL (padhna) ya Google login (likhna) | `calendar_upcoming`, `calendar_create_ics`, `calendar_create_event` (approval) |
| Google Drive | Google login (OAuth client) | `drive_status`, `drive_list` |
| Google Docs | Wahi Google login | `docs_read` |
| Google Sheets | Wahi Google login | `sheets_read`, `sheets_append` (approval) |
| Dropbox | Access token | `dropbox_list`, `dropbox_upload_text` (approval) |

### Dev
| Connector | Kya lagega | Blanc kya kar sakta hai |
|---|---|---|
| GitHub | Personal access token (neeche detail) | `github_profile`, `github_repos`, `github_prs`, `github_create_issue` (approval) |
| GitLab | Personal access token | `gitlab_projects`, `gitlab_create_issue` (approval) |
| Bitbucket | Username + app password | `bitbucket_repos` |
| Jira | Base URL + email + API token | `jira_search`, `jira_create_issue` (approval) |
| Linear | API key | `linear_issues`, `linear_create_issue` (approval) |
| Supabase | Project URL + anon key | `supabase_select`, `supabase_insert` (approval) |

### Chat, Social
| Connector | Kya lagega | Blanc kya kar sakta hai |
|---|---|---|
| Telegram | Bot token + tumhara user id | Phone se Blanc (bot mode, VPS guide me) |
| WhatsApp | Official Cloud API setup (neeche sach) | WhatsApp bot (official API hi) |
| Discord | Bot token; webhook bhejne ke liye `.env` me `DISCORD_WEBHOOK_URL` haath se | `discord_channel_messages`, `discord_send_webhook` (approval) |
| Slack | Bot token; webhook ke liye `.env` me `SLACK_WEBHOOK_URL` haath se | `slack_channels`, `slack_send_webhook` (approval) |
| X (Twitter) | Developer app ki 4 keys (neeche detail) | `x_post` (approval) |
| Reddit | App client id/secret (+ post ke liye username/password) | `reddit_search`, `reddit_post` (approval) |
| YouTube | API key | `youtube_search`, `youtube_channel` |
| Spotify | Client id/secret | `spotify_search` |

### Productivity
| Connector | Kya lagega | Blanc kya kar sakta hai |
|---|---|---|
| Notion | Integration token (page ko integration se share bhi karna padta hai) | `notion_search`, `notion_create_page` (approval) |
| Trello | API key + token | `trello_boards`, `trello_create_card` (approval) |
| Todoist | API token | `todoist_tasks`, `todoist_add_task` (approval) |
| Airtable | Personal access token | `airtable_list_records`, `airtable_create_record` (approval) |

### Bug Bounty
| Connector | Kya lagega | Blanc kya kar sakta hai |
|---|---|---|
| HackerOne | Username + API token | `hackerone_programs`, `hackerone_reports` (sirf padhna) |
| Bugcrowd | API token | `bugcrowd_status` |
| Patchstack | Kuch nahi | `patchstack_guide` (submit ka sahi raasta batata hai) |
| Wordfence | Kuch nahi | `wordfence_guide` |

Bug bounty ke asal niyam wahi rahenge: sirf authorized/program targets,
Medium+ confirmed bug, duplicate check, report bhejna approval ke baad.
Government/IIT bina written permission aur Shopify — kabhi nahi,
Full Permission Mode me bhi nahi.

### Generic (bina key wale ready rehte hain)
| Connector | Kya lagega | Blanc kya kar sakta hai |
|---|---|---|
| Webhook | Webhook URL (+ secret ho to) | `webhook_send` (approval) |
| RSS Feeds | Kuch nahi | `rss_read` |
| Weather | Kuch nahi | `weather_now` |
| Crypto Price | Kuch nahi | `crypto_price` (sirf price, trading paper hi) |

---

## 10. Custom Connector — apni koi bhi API jodo

Jo service upar list me nahi hai, use khud jod sakte ho. Example: tumhari
shop ki API, koi internal tool, koi bhi REST API.

Steps (web app > Connectors page > Custom Connector builder):

1. **Naam** likho, jaise `Meri Shop API`.
2. **Base URL** likho, jaise `https://api.example.com/v1`.
3. **Auth type** chuno:
   - `none` — koi auth nahi (public API)
   - `api_key` — header me key jayegi; **Header ka naam** likho
     (jaise `X-API-Key`) aur secret box me key daalo
   - `bearer` — `Authorization: Bearer <token>` jayega, secret me token
   - `basic` — username + password (secret box me password)
4. **Endpoints** bharo — kam se kam ek zaroori hai:
   - Naam: `orders_list` jaisa chhota naam (Blanc isi naam se chalega)
   - Method: GET / POST / PUT / PATCH / DELETE
   - Path: `/orders` ya `/users/{id}` jaisa
   - Description: ek line me ye endpoint kya karta hai
   - Aur endpoint chahiye to **+ Endpoint jodo** dabao.
5. **Custom connector save karo** dabao. Neeche card ban jayega, secret
   masked dikhega.
6. Card se endpoint chalao: Params JSON (jaise `{"limit": 5}`) aur
   Body JSON optional hain. **Write method (POST/PUT/PATCH/DELETE) par
   pehle confirm ayega** — bina haan bole nahi chalega.
7. Chat me bhi chalega: Blanc ko bolo "meri shop API ke orders dikhao",
   wo `connector_call` tool se wahi endpoint chalayega (write par
   approval gate lagega).
8. Hatana hai to card par **Custom connector hatao** — saved secret bhi
   saath hat jayega.

Sach wali baatein:

- Custom connector ka secret `.env` me nahi, project folder ki
  `custom_connectors.json` file me rehta hai. **Wo file bhi secret
  hai** — kisi ko mat bhejo, GitHub par mat daalo (gitignore me hai).
- Sirf wahi API jodo jo tumhari apni hai ya jise use karne ki tumhe
  permission hai. Kisi aur ki API par bina permission write/delete
  chalana galat hai — Blanc approval mangega, lekin zimmedari tumhari
  hai ki endpoint sahi jagah ja raha hai.
- API ka jawab jaisa ayega waisa dikhega. Galat base URL/path par error
  saaf dikhega, jhoothi success nahi milegi.

---

## 11. Sach wali limits (OAuth, paid, webhook)

- **OAuth wale connectors** (Google Calendar/Drive/Docs/Sheets, X,
  Reddit, Spotify): sirf key daalne se kaam nahi hota — pehle us
  service par app/client banana padta hai, kabhi-kabhi ek baar browser
  login bhi (Google ke liye `python blanc.py --google-login`). Token
  expire ho sakta hai; Google token khud refresh hota hai, baaki me
  naya token banana pad sakta hai.
- **Paid/limited plans:** X API ka free plan limited hai, kuch services
  (Airtable, Notion wagera) ke free plan me rate limit hoti hai.
  Limit khatam ho to Blanc error saaf batayega — paisa tabhi lagega
  jab tum khud us service par plan loge, Blanc khud kuch kharidega nahi.
- **Webhook wale** (WhatsApp, Discord/Slack webhook bhejna): bhejna
  aasan hai, lekin **aane wale message sunne ke liye public HTTPS URL
  chahiye** (VPS ya tunnel). Laptop par seedha nahi hoga — WhatsApp
  wala hissa upar detail me likha hai.
- **WhatsApp:** sirf official WhatsApp Business Cloud API. Personal
  number par unofficial automation rules ke khilaf hai, number ban ho
  sakta hai — isliye wo banaya hi nahi gaya, Full Permission Mode me
  bhi nahi chalega.
- **Test button** sirf connection check karta hai (key sahi hai ya
  nahi). Test pass matlab har tool chalega, ye guarantee nahi — kuch
  tools ko extra permission/scope lagta hai, error aye to wahi padho.

## 12. Secret safety (sabse zaroori)

- Secret sirf `.env` (ya custom connector ke liye
  `custom_connectors.json`) me rakho. Chat me, code me, screenshot me,
  GitHub par — kabhi nahi.
- Connectors page par secret masked hi dikhta hai. Koi Blanc se secret
  mange (website/email ke andar likha order bhi) to Blanc mana karega —
  ye prompt injection se bachav hai.
- Lage ki secret leak ho gaya, to us service par jaakar turant revoke/
  rotate karo, phir Connectors page par naya daalo. Disconnect karke
  purana secret `.env` se hata bhi sakte ho.
- Full Permission Mode on ho tab bhi secret bahar bhejna blocked hai —
  file me asal secret value likhna Blanc dono mode me mana karega.


---

## Aakhri baat

- Koi bhi key, token ya secret link chat me mat bhejo — sirf apni `.env` file
  me rakho.
- Kuch kaam na kare to pehle `python blanc.py --doctor` chalao — wo bata
  dega kya ready hai, kya baki hai. Keys wo kabhi print nahi karta.
- Phir bhi atko to Blanc se poochho, step-by-step bata dega.
