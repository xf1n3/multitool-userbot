# multitool-userbot

just a personal telegram userbot made with telethon(made with ai). has a bunch of handy stuff like notes, reminders, timers, clipboard slots, video downloading, voice to text, webpage screenshots, afk replies, keyword watcher, autoposting and some other tools

## what you need first

* python 3.10 or newer
* git
* ffmpeg (needed for `.mp3` conversion)
* your telegram `API_ID` and `API_HASH` from [my.telegram.org](https://my.telegram.org/apps)

if you're on ubuntu/debian install ffmpeg like this:
```bash
sudo apt update && sudo apt install -y ffmpeg
```

## setup

clone the repo, make a venv and install the libraries:
```bash
git clone https://github.com/xf1n3/multitool-userbot
cd multitool-userbot
python3 -m venv venv
source venv/bin/activate
pip install telethon qrcode[pil] requests langdetect deep-translator aiohttp yt-dlp faster-whisper pillow playwright
```

also install chromium so `.web` screenshots work:
```bash
playwright install chromium
```

now open `xfinww_userbot.py` and put your telegram credentials at the top:
```bash
nano xfinww_userbot.py
```

```python
API_ID = 123456
API_HASH = 'your_api_hash'
SESSION_NAME = 'xfinww_session'
PREFIX = '.'
```

## first run

run it once manually to log into your telegram account and create the session file:
```bash
source venv/bin/activate
python3 xfinww_userbot.py
```
enter your phone number and login code. once it says `Userbot started` hit `Ctrl + C` to stop it

## running 24/7 in the background (systemd)

if you want it running all the time on your server and restarting if anything crashes:

create the service file:
```bash
mkdir -p ~/.config/systemd/user
nano ~/.config/systemd/user/xfinww-userbot.service
```

paste this inside (change the paths if your folder is somewhere else):
```ini
[Unit]
Description=MultiTool Telegram Userbot
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
WorkingDirectory=%h/multitool-userbot
ExecStart=%h/multitool-userbot/venv/bin/python3 %h/multitool-userbot/xfinww_userbot.py
Restart=always
RestartSec=10

[Install]
WantedBy=default.target
```

enable and start it:
```bash
systemctl --user daemon-reload
systemctl --user enable --now xfinww-userbot
```

also run this so it doesn't die when you close ssh:
```bash
loginctl enable-linger $USER
```

## useful commands

* restart the bot:
  ```bash
  systemctl --user restart xfinww-userbot
  ```
* check if it's running:
  ```bash
  systemctl --user status xfinww-userbot
  ```
* watch live logs:
  ```bash
  journalctl --user -u xfinww-userbot -f
  ```
* stop it:
  ```bash
  systemctl --user stop xfinww-userbot
  ```
## windows setup

yeah it works on windows too, just without `systemd`

1. install **python 3.10+** (make sure to check **"Add Python to PATH"** during install) and **git**
2. install **ffmpeg** so `.mp3` works (run this in powershell or cmd):
   ```powershell
   winget install Gyan.FFmpeg
   ```
   *(restart your terminal after installing so windows sees `ffmpeg`)*

3. clone the repo, create a venv and install everything:
   ```powershell
   git clone https://github.com/xf1n3/multitool-userbot
   cd multitool-userbot
   python -m venv venv
   venv\Scripts\activate
   pip install telethon qrcode[pil] requests langdetect deep-translator aiohttp yt-dlp faster-whisper pillow playwright
   playwright install chromium
   ```

4. open `xfinww_userbot.py` in any editor and put your `API_ID` and `API_HASH` at the top

5. run it:
   ```powershell
   python xfinww_userbot.py
   ```
   enter your phone number and login code on the first launch. to keep it running just leave the terminal window open (or add a `.bat` shortcut to `shell:startup` if you want it on boot)

## commands (prefix `.`)

### general & info

| command | example | what it does |
| :--- | :--- | :--- |
| `.ping` | `.ping` | checks if the bot is alive and shows response delay |
| `.help` | `.help` or `.help media` | shows command list or details for a category (`notes`, `reminders`, `clip`, `media`, `watch`, `autopost`, `utils`) |
| `.user` | `.user` (or reply / `@username` / `id`) | shows info about a telegram user (id, username, status, dc, bio) |
| `.info` | `.info` | shows current chat info (id, type, members count) |
| `.stat` | `.stat` | shows chat stats based on recent messages (top active users, message count) |
| `.wiki` | `.wiki python` or `.wiki ru питон` | searches wikipedia and sends a short summary |
| `.weather` | `.weather Bishkek` | shows current weather and forecast for a city |
| `.github` | `.github` | sends link to the bot's github repo |
| `.resourcepack` | `.resourcepack` | sends link to the custom minecraft resourcepack |

### utilities & math

| command | example | what it does |
| :--- | :--- | :--- |
| `.qr` | `.qr https://example.com` (or reply) | generates a qr code image from text or link |
| `.translate` / `.tr` | `.tr en привет` or `.tr hello` (or reply) | translates text to english (or any target language code) |
| `.calc` | `.calc 2 + 2 * 5` | solves math expressions |
| `.convert` | `.convert 100 usd to kgs` or `.convert 10 km to miles` | converts currencies, temperature, length, weight and volume |
| `.date` | `.date` or `.date 31.12.2026` | shows current time or counts days until/since a target date |
| `.random` | `.random 1 100` | picks a random number in the given range |
| `.choose` | `.choose pizza, burger, sushi` | picks one random option from a comma-separated list |

### notes

| command | example | what it does |
| :--- | :--- | :--- |
| `.noteadd` | `.noteadd todo buy milk` (or reply) | saves a new note under the given name |
| `.note` | `.note todo` | sends the saved note |
| `.notes` | `.notes` | lists all saved notes |
| `.notedel` | `.notedel todo` | deletes a saved note |

### reminders & timers

| command | example | what it does |
| :--- | :--- | :--- |
| `.remind` | `.remind 10m check oven` | sends you a reminder in saved messages after `s`/`m`/`h`/`d` |
| `.reminders` | `.reminders` | shows all active reminders with their ids |
| `.reminddel` | `.reminddel 1` | cancels an active reminder by id |
| `.timer` | `.timer 5m` | starts a live countdown timer right in the chat message |
| `.timerstop` | `.timerstop` | stops the running timer in the current chat |

### clipboard

| command | example | what it does |
| :--- | :--- | :--- |
| `.clipadd` | `.clipadd pass 12345` (or reply) | saves text into a named clipboard slot |
| `.clip` | `.clip pass` | previews what's stored in a slot |
| `.paste` | `.paste pass` | replaces your message with the text from that slot |
| `.cliplist` | `.cliplist` | shows all saved clipboard slots |
| `.clipdel` | `.clipdel pass` | deletes a clipboard slot |

### media & web

| command | example | what it does |
| :--- | :--- | :--- |
| `.video` | `.video <url>` | downloads video from youtube, tiktok, instagram or pinterest |
| `.mp3` | `.mp3` (reply to video or voice) | extracts audio and converts it to `.mp3` |
| `.text` | `.text` (reply to voice or video note) | transcribes speech to text using faster-whisper |
| `.png` | `.png` (reply to sticker or image) | converts a static sticker or image into a `.png` file |
| `.web` | `.web https://example.com` or `.web full <url>` | takes a desktop screenshot of a webpage (`full` captures the whole page) |

### automation

| command | example | what it does |
| :--- | :--- | :--- |
| `.afk` | `.afk sleeping` / `.afk off` | toggles afk mode and auto-replies when someone tags or dms you |
| `.watch` | `.watch add word` / `del` / `list` / `clear` | notifies you in saved messages whenever a keyword appears in any chat |
| `.autopost` | `.autopost add @chat 30m hello` / `del` / `list` | automatically sends a message to a chat on a timer (`m`/`h`/`d`) |

