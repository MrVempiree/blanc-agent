# Blanc ko VPS par chalana (24/7, phone se use karo)

Bro, laptop band karte hi Blanc bhi band ho jata hai. VPS ek chhota sa
computer hai jo internet par 24/7 chalta rehta hai — Blanc wahan laga do,
phir phone se Telegram par message karo, Blanc wahi se jawab dega aur
kaam karega. Laptop khula rakhne ki tension khatam.

**Sach wali baat pehle:** VPS free nahi hota. Sabse chhota wala plan
lagbhag **Rs 400–700 per month** padega (provider aur plan par depend
karta hai). Blanc ko zyada power nahi chahiye — 1 CPU aur 1 GB RAM wala
sabse sasta plan kaafi hai, kyunki sochne ka kaam API karti hai.
Paisa tabhi lagana jab tumhe sach me 24/7 wala fayda chahiye ho.

---

## Step 1: VPS lo

Koi bhi provider chalega (Hetzner, DigitalOcean, Vultr, Contabo wagera —
jo sasta aur bharosemand lage). Order karte time:

- **OS: Ubuntu 24.04** (ya jo latest Ubuntu LTS mile)
- Sabse chhota plan (1 vCPU / 1–2 GB RAM)
- Location: jo India ke paas ho (Singapore/Mumbai mile to best, jawab tez aayega)
- Login ke liye SSH key lagao, sirf password par mat raho

VPS milne par tumhe ek IP address aur login milega. Apne laptop se
Command Prompt / PowerShell me:

```
ssh tumhara-username@VPS-KA-IP
```

Pehli baar "yes" type karna pad sakta hai, normal hai.

## Step 2: Python lagao (VPS par)

SSH se andar jaakar ye chalao:

```
sudo apt update
sudo apt install -y python3 python3-pip unzip
python3 --version
```

Python 3.9 ya usse upar hona chahiye. Ubuntu 24.04 me naya wala hi aata hai.
Blanc ka core sirf standard library use karta hai, pip se kuch zaroori nahi hai.
Optional cheezein (voice note / PDF) chahiye hon to baad me:

```
pip3 install --break-system-packages edge-tts reportlab
```

Playwright (browser) VPS par bhaari padega, chhote plan par mat lagana.

## Step 3: Blanc ki files VPS par bhejo

Laptop par Blanc ke folder ko zip karo (`.env` file zip me **mat** dalna,
wo alag se banegi — Step 4 dekho). Phir laptop se:

```
scp blanc-agent.zip tumhara-username@VPS-KA-IP:~/
```

Phir VPS par:

```
cd ~
unzip blanc-agent.zip
cd blanc-agent
ls
```

`blanc.py` dikhna chahiye. Folder ka naam/path yaad rakho, Step 5 me lagega.

## Step 4: .env file banao (keys sirf yahi rahengi)

VPS par, Blanc ke folder ke andar:

```
cp .env.example .env
nano .env
```

Isme apni cheezein bharo:

- Kam se kam ek AI provider ki key (Gemini ya Groq ki free key chalegi)
- Telegram ke liye ye do line aur daalo (`.env.example` me na hon to khud jod do):

```
TELEGRAM_BOT_TOKEN=BotFather-se-mila-token-yahan
TELEGRAM_ALLOWED_USER_ID=tumhara-number-wala-id-yahan
```

Bot token aise milega: Telegram me **@BotFather** ko `/newbot` likho.
Apna user id aise milega: **@userinfobot** ko koi message bhejo.

Save karne ke liye nano me `Ctrl+O`, phir Enter, phir `Ctrl+X`.

Phir .env ko private kar do, taaki VPS par koi aur user use padh na sake:

```
chmod 600 .env
```

**Keys ka rule, hamesha:** key sirf `.env` me. Chat me kabhi nahi, kisi ko
bhejna nahi, GitHub par upload nahi. Agar kabhi galti se key bahar chali
jaye to turant nayi key banao aur purani band kar do.

## Step 5: Pehle haath se test karo

Service lagane se pehle ek baar khud chala kar dekho:

```
python3 blanc_doctor.py
python3 blanc.py --telegram
```

Doctor report me Python, .env aur provider par `[OK]` aana chahiye.
Bot chalne par phone se apne bot ko `/start` bhejo — Blanc ka jawab aana
chahiye. Jawab aa gaya to `Ctrl+C` dabakar band karo aur Step 6 par jao.
Jawab na aaye to pehle yahi theek karo, service baad me.

## Step 6: systemd service lagao (khud chale, khud uthe)

`blanc.service` file me pehle do cheezein badlo (file me "BADLO" likha hai):

- `User=` ke aage tumhara VPS username
- `/home/blanc/blanc-agent` ki jagah tumhare Blanc folder ka asal path

Phir:

```
sudo cp blanc.service /etc/systemd/system/blanc.service
sudo systemctl daemon-reload
sudo systemctl enable --now blanc
systemctl status blanc
```

`active (running)` dikhe to ho gaya bro. Ab:

- VPS restart ho ya Blanc crash ho — service khud dobara utha degi
  (`Restart=on-failure` laga hai).
- Live log dekhna ho: `journalctl -u blanc -f` (band karne ke liye Ctrl+C)
- Band karna ho: `sudo systemctl stop blanc`
- Dobara chalana ho: `sudo systemctl start blanc`
- Code update karke bhejo to: `sudo systemctl restart blanc`

## Step 7: Phone se use karo

Telegram kholo, apne bot ko message karo — bas wahi Blanc hai.
Sensitive kaam (mail bhejna, post karna, delete karna) se pehle bot
**Approve/Deny button** bhejega. Bina tumhari haan ke kuch nahi hoga,
aur jawab na do to kaam ruk jayega (deny maan liya jayega).

---

## Security notes (ye wala hissa dhyaan se padho bro)

1. **Allowed user id hi taala hai.** Bot sirf `TELEGRAM_ALLOWED_USER_ID`
   wale bande ki baat sunta hai, baaki sab ignore. Ye id galat daala to
   ya to tum khud bahar reh jaoge, ya galat banda andar aa jayega — number
   do baar check karke daalna.
2. **Bot token = chabi.** Jiske paas token hai wo bot ko chala sakta hai.
   Token sirf `.env` me rakho. Shak ho ki leak ho gaya to @BotFather me
   `/revoke` karke naya token banao aur `.env` badal do.
3. **SSH suraksha:** SSH key se login karo, mazboot password rakho,
   aur ho sake to password login band kar do. VPS ka root password kisi
   ko mat do.
4. **Update karte raho:** mahine me ek baar `sudo apt update && sudo apt upgrade`
   chala do.
5. **Backup:** Blanc ki yaadein `blanc_memory.db` me hain. Kabhi-kabhi
   backup le lo: `python3 blanc_backup.py export blanc-backup.json`
   aur file apne laptop par bhi copy kar lo (`scp` se). Backup file me
   yaadein saaf text me hoti hain — private rakho.
6. **Paisa:** VPS ka bill har mahine katega. Kaam na ho to provider ki
   site se VPS delete kar do, warna bill aata rahega.

## Kuch gadbad ho to

- Bot jawab nahi de raha: `systemctl status blanc` aur
  `journalctl -u blanc -n 50` dekho, error wahi dikhega.
- "Telegram bot abhi set nahi hai" wala message: `.env` me
  `TELEGRAM_BOT_TOKEN` ya `TELEGRAM_ALLOWED_USER_ID` missing/galat hai.
- Provider error: `python3 blanc_doctor.py` chalao, kaunsi key missing
  hai wo bata dega (value kabhi nahi dikhata, sirf naam).
- Service start hi nahi hoti: `blanc.service` me `User=` aur folder ka
  path check karo — aksar yahi do cheezein galat hoti hain.
