# Cheers Music Manager Bot

A Python Telegram bot for your **Cheers** channel. Manage formatted caption templates entirely through Telegram buttons.

## What it does

- Watches new channel posts in the channel you configure.
- Processes audio, voice, video, and audio-document posts.
- Appends a saved formatted template to the post caption.
- Supports **Random**, **Fixed**, **Sequential**, and **Manual per song** selection modes.
- Lets an administrator add, preview, edit, delete, and select templates through Telegram buttons.
- Stores templates and settings in SQLite, so they survive restarts.
- Preserves Telegram formatting entities (bold, italic, underline, strikethrough, links, blockquotes, spoilers, code, and supported entity types).

### Telegram caption limit

Telegram captions have a maximum length of 1,024 characters. If the original caption plus the selected template exceeds that limit, the bot leaves the original caption unchanged and posts the template as a reply to the song.

The bot edits the Telegram post's caption; it does not rewrite the audio file's embedded title/artist metadata.

## 1. Create your bot

1. Open Telegram and talk to [@BotFather](https://t.me/BotFather).
2. Send `/newbot` and follow the instructions.
3. Copy the bot token.

## 2. Configure the bot

Python 3.10 or newer is recommended.

```bash
python -m venv .venv
```

Activate it:

**Linux/macOS**
```bash
source .venv/bin/activate
```

**Windows PowerShell**
```powershell
.venv\Scripts\Activate.ps1
```

Install packages:

```bash
pip install -r requirements.txt
```

Copy `.env.example` to `.env`, then fill in:

- `BOT_TOKEN`: the token from BotFather.
- `ADMIN_IDS`: your numeric Telegram user ID. Multiple IDs can be separated by commas.

Do not share `.env` or your bot token with anyone.

## 3. Add the bot to Cheers

1. Add the bot to your Cheers channel.
2. Promote it to **administrator**.
3. Enable permission to **Post Messages** and **Edit Messages**.
4. Open the bot in a private chat and press **Start**.
5. In the bot menu, press **Set channel** and send your public channel username (such as `@CheersMusic`) or the numeric channel ID.

For a private channel, use its numeric ID. The bot must already be an administrator.

## 4. Run

```bash
python bot.py
```

Keep the process running. For a permanent deployment, run it on a VPS or another always-on host using a process manager such as systemd or Docker.

## 5. Use it in Telegram

- Press **Add message**, then send the exact text with the formatting you want.
- Open **My messages** to preview, edit, delete, or choose a fixed template.
- Press **Mode** to choose:
  - **Random**: randomly chooses one saved template for each song.
  - **Fixed**: always uses the selected template.
  - **Sequential**: rotates through templates in order.
  - **Manual per song**: sends you a private message with buttons for each new song.

For Manual mode, each admin who should receive selection prompts must open the bot privately and press **Start** first.

You can send a formatted text directly to the bot at any time to save it as a new template. To change a saved template, use **My messages → choose template → Edit**.

## Notes and limitations

- The bot only processes **new** channel posts after it has been configured. It does not retroactively edit older posts.
- The bot needs to remain an administrator in the channel.
- The bot cannot reproduce formatting that Telegram does not expose as message entities.
- Telegram does not allow bots to edit the underlying audio file's embedded metadata through a channel post.
- The SQLite database file (`cheers_bot.sqlite3` by default) contains your templates and settings. Back it up periodically.
- Manual-selection prompts are kept in memory; if the bot restarts before you choose a template, that pending prompt expires.
- Keep your bot token private. If it leaks, revoke it with BotFather.
