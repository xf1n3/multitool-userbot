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
pip install -r requirements.txt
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
   pip install -r requirements.txt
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
* `.ping` — checks bot status and latency.
* `.help [category]` — list of commands or help for specific sections (`notes`, `reminders`, `clip`, `media`, `watch`, `autopost`, `utils`).
* `.user` / `.info` — Telegram user info (ID, username, status, DC, bio).
* `.stat` — chat statistics based on recent messages (active users, message counter).
* `.wiki <query>` — brief summary from English Wikipedia.
* `.weather <city>` — current weather and forecast.
* `.github` / `.git` — link to the author's GitHub.
* `.resourcepack` — link to the custom Minecraft resource pack.

### utilities & math
* `.qr <text/link>` — generates a QR code.
* `.translate` / `.tr` — translates text (defaults to English).
* `.calc <expression>` — simple calculator.
* `.convert <amount>` — currency converter (`RUB`, `USD`, `EUR` using Central Bank exchange rates).
* `.date` — current date and day of the week.
* `.random` / `.rand` — random number within a specified range.
* `.choose <option1>/<option2>` — picks a random option.

### notes & reminders
* **Notes:** `.noteadd` (create), `.note <id>` (view), `.notes` (list), `.notedel <id>` (delete).
* **Reminders:** `.remind <time> <text>`, `.reminders` (list), `.reminddel <id>` (delete).
* **Timers:** `.timer <time>` (in-message countdown), `.timerstop` (stop).

### clipboard, media & automation
* **Clipboard:** `.clip`, `.paste`, `.clipadd`, `.cliplist`, `.clipdel`.
* **Media & Web:** `.video <url>` (YouTube, TikTok, IG, Pinterest), `.mp3` (extract audio), `.text` (speech transcription), `.png` (convert sticker/image), `.web <url>` (webpage screenshot).
* **Automation:** `.afk` (AFK mode), `.watch` (keyword tracking), `.autopost` (scheduled auto-messages).

## local AI assistant (llama.cpp)

The userbot supports a local AI assistant powered by `llama.cpp`. No external AI API is required. The model is loaded only when the assistant is enabled.

### installation

On Arch Linux:

```bash
sudo pacman -S llama-cpp
llama-server --version
```

Make sure `llama-server` is available in your `PATH`.

### model setup

Create a `models` directory next to `xfinww_userbot.py` and place your `.gguf` model inside:

```bash
mkdir -p models
```

On the first launch, the assistant automatically creates `ai_config.json`. You can also copy the example configuration:

```bash
cp ai_config.example.json ai_config.json
```

Set the `model` option to your model's filename:

```json
"model": "your-model.gguf"
```

### usage

Start the userbot normally:

```bash
source venv/bin/activate
python3 xfinww_userbot.py
```

Available Telegram commands:

- `.ai on` — enable the assistant and start the local model server.
- `.ai off` — disable the assistant and stop the server managed by the userbot.
- `.ai status` — show assistant status.
- `.ai models` — list available GGUF models.
- `.ai model <filename>` — switch the active model.
- `.ai reset` — clear conversation history for the current chat.
- `.ai <message>` — send a message to the local assistant.

### configuration

The assistant settings are stored in `ai_config.json`. You can configure:

- Model filename and server command.
- CPU threads and context size.
- Batch and micro-batch sizes.
- KV cache types and Flash Attention.
- Temperature, top-p and maximum response tokens.
- System prompt and request timeout.
- Additional `llama-server` arguments.

Conversation history is stored separately in `ai_history.json`.

The default server address is `127.0.0.1:9931`. The assistant does not expose the API to your local network by default.

When disabled, the assistant does not start or load the model. If you started `llama-server` manually, the userbot cannot stop that external process.
