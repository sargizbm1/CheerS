import json
import logging
import os
import random
import sqlite3
import uuid
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv
from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    MessageEntity,
    Update,
)
from telegram.constants import ChatMemberStatus
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

load_dotenv()
TOKEN = os.getenv("BOT_TOKEN", "").strip()
DB_PATH = os.getenv("DB_PATH", "cheers_bot.sqlite3")
ADMIN_IDS = {
    int(x.strip()) for x in os.getenv("ADMIN_IDS", "").split(",")
    if x.strip().lstrip("-").isdigit()
}
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()

logging.basicConfig(
    level=getattr(logging, LOG_LEVEL, logging.INFO),
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
log = logging.getLogger("cheers-bot")

# Manual selections are short-lived and kept in memory.
PENDING = {}


def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with db() as con:
        con.execute("""
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
        """)
        con.execute("""
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                body TEXT NOT NULL,
                entities TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)
        con.execute("""
            CREATE TABLE IF NOT EXISTS admins (
                user_id INTEGER PRIMARY KEY
            )
        """)
        con.execute("""
            CREATE TABLE IF NOT EXISTS processed (
                chat_id INTEGER NOT NULL,
                message_id INTEGER NOT NULL,
                processed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY(chat_id, message_id)
            )
        """)
        # Environment admins are synced into the database on every start.
        for user_id in ADMIN_IDS:
            con.execute("INSERT OR IGNORE INTO admins(user_id) VALUES (?)", (user_id,))
        con.execute("INSERT OR IGNORE INTO settings(key, value) VALUES('mode', 'random')")


def setting(key: str, default: Optional[str] = None):
    with db() as con:
        row = con.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def set_setting(key: str, value: str):
    with db() as con:
        con.execute(
            "INSERT INTO settings(key, value) VALUES(?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, str(value)),
        )


def is_admin(user_id: int) -> bool:
    with db() as con:
        row = con.execute("SELECT 1 FROM admins WHERE user_id=?", (user_id,)).fetchone()
    return row is not None


def all_admins():
    with db() as con:
        return [r["user_id"] for r in con.execute("SELECT user_id FROM admins")]


def add_admin(user_id: int):
    with db() as con:
        con.execute("INSERT OR IGNORE INTO admins(user_id) VALUES (?)", (user_id,))


def get_messages():
    with db() as con:
        return con.execute("SELECT * FROM messages ORDER BY id").fetchall()


def get_message(message_id: int):
    with db() as con:
        return con.execute("SELECT * FROM messages WHERE id=?", (message_id,)).fetchone()


def save_message(title: str, body: str, entities: list):
    with db() as con:
        cur = con.execute(
            "INSERT INTO messages(title, body, entities) VALUES (?, ?, ?)",
            (title, body, json.dumps(entities, ensure_ascii=False)),
        )
        return cur.lastrowid


def update_message(message_id: int, title: str, body: str, entities: list):
    with db() as con:
        con.execute(
            "UPDATE messages SET title=?, body=?, entities=? WHERE id=?",
            (title, body, json.dumps(entities, ensure_ascii=False), message_id),
        )


def delete_message(message_id: int):
    was_fixed = setting("fixed_message_id") == str(message_id)
    with db() as con:
        con.execute("DELETE FROM messages WHERE id=?", (message_id,))
    if was_fixed:
        set_setting("fixed_message_id", "")


def mark_processed(chat_id: int, message_id: int):
    with db() as con:
        cur = con.execute(
            "INSERT OR IGNORE INTO processed(chat_id, message_id) VALUES (?, ?)",
            (chat_id, message_id),
        )
        return cur.rowcount == 1


def main_keyboard():
    mode = setting("mode", "random")
    channel = setting("channel_id", "not set")
    rows = [
        [InlineKeyboardButton("➕ Add message", callback_data="add")],
        [InlineKeyboardButton("🗂 My messages", callback_data="list")],
        [InlineKeyboardButton("🎛 Mode: " + mode.title(), callback_data="modes")],
        [InlineKeyboardButton("📢 Set channel", callback_data="channel")],
        [InlineKeyboardButton("ℹ️ Help", callback_data="help")],
    ]
    return InlineKeyboardMarkup(rows)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not user:
        return
    if not is_admin(user.id):
        await update.effective_message.reply_text(
            "⛔ You are not authorized to control this bot.\n"
            "Ask the bot owner to add your Telegram user ID to ADMIN_IDS."
        )
        return
    await update.effective_message.reply_text(
        "🎵 *Cheers Music Manager*\n\n"
        "Manage your saved captions and choose how each new song is edited.\n"
        "Send a formatted text message to this chat to save it as a template.",
        reply_markup=main_keyboard(),
        parse_mode="Markdown",
    )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_user or not is_admin(update.effective_user.id):
        return
    await update.effective_message.reply_text(
        "How to use Cheers Music Manager:\n\n"
        "1. Add the bot as an administrator in your channel and allow it to "
        "post messages and edit messages.\n"
        "2. Open this bot privately and press Start.\n"
        "3. Use Set channel and send the channel username (for example @mychannel) "
        "or numeric chat ID.\n"
        "4. Add templates by pressing Add message, then send the text with the "
        "formatting you want.\n"
        "5. Choose Random, Fixed, Sequential or Manual mode.\n\n"
        "The bot edits the caption of new audio/video posts. If the combined "
        "caption would exceed Telegram's caption limit, it sends the template "
        "as a reply beneath the song instead.\n\n"
        "Formatting supported by Telegram (bold, italic, underline, quote, "
        "links, spoiler, code, etc.) is retained when Telegram provides it as "
        "message entities."
    )


async def show_modes(query):
    current = setting("mode", "random")
    labels = [
        ("🎲 Random", "random"),
        ("📌 Fixed", "fixed"),
        ("🔁 Sequential", "sequential"),
        ("🖐 Manual per song", "manual"),
    ]
    rows = []
    for label, value in labels:
        mark = " ✓" if current == value else ""
        rows.append([InlineKeyboardButton(label + mark, callback_data=f"mode:{value}")])
    rows.append([InlineKeyboardButton("⬅️ Back", callback_data="home")])
    await query.edit_message_text(
        "Choose how the bot selects a saved message:\n\n"
        "• Random — a random saved message for every song.\n"
        "• Fixed — always use your selected message.\n"
        "• Sequential — rotate through saved messages.\n"
        "• Manual — the bot asks you to choose for each song.",
        reply_markup=InlineKeyboardMarkup(rows),
    )


async def show_messages(query, page=0):
    items = get_messages()
    if not items:
        await query.edit_message_text(
            "You haven't saved any messages yet.",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("➕ Add message", callback_data="add")],
                [InlineKeyboardButton("⬅️ Back", callback_data="home")],
            ]),
        )
        return
    per_page = 8
    start_index = page * per_page
    page_items = items[start_index:start_index + per_page]
    rows = []
    for item in page_items:
        title = item["title"][:30]
        rows.append([InlineKeyboardButton(f"#{item['id']} · {title}", callback_data=f"view:{item['id']}")])
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton("◀️", callback_data=f"page:{page-1}"))
    if start_index + per_page < len(items):
        nav.append(InlineKeyboardButton("▶️", callback_data=f"page:{page+1}"))
    if nav:
        rows.append(nav)
    rows.append([InlineKeyboardButton("➕ Add message", callback_data="add")])
    rows.append([InlineKeyboardButton("⬅️ Back", callback_data="home")])
    await query.edit_message_text(
        f"Saved messages: {len(items)}\nChoose one to preview or manage:",
        reply_markup=InlineKeyboardMarkup(rows),
    )


async def show_message(query, message_id):
    item = get_message(message_id)
    if not item:
        await query.answer("That message no longer exists.", show_alert=True)
        return
    preview = item["body"]
    if len(preview) > 700:
        preview = preview[:700] + "…"
    rows = [
        [InlineKeyboardButton("⭐ Use as fixed message", callback_data=f"fixed:{message_id}")],
        [InlineKeyboardButton("✏️ Edit", callback_data=f"edit:{message_id}")],
        [InlineKeyboardButton("🗑 Delete", callback_data=f"delete:{message_id}")],
        [InlineKeyboardButton("⬅️ Back to messages", callback_data="list")],
    ]
    await query.edit_message_text(
        f"Message #{message_id} — {item['title']}\n\n{preview}",
        reply_markup=InlineKeyboardMarkup(rows),
    )


async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user = query.from_user
    if not is_admin(user.id):
        await query.answer("Not authorized.", show_alert=True)
        return
    data = query.data or ""

    if data == "home":
        await query.edit_message_text("🎵 Cheers Music Manager", reply_markup=main_keyboard())
    elif data == "help":
        await query.edit_message_text(
            "Add the bot as a channel administrator with permission to edit and post messages. "
            "Set your channel, then add templates by sending formatted text to this bot.\n\n"
            "Use Random, Fixed, Sequential or Manual mode. The bot processes new audio/video "
            "posts only; old posts are not changed automatically.",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Back", callback_data="home")]]),
        )
    elif data == "modes":
        await show_modes(query)
    elif data.startswith("mode:"):
        mode = data.split(":", 1)[1]
        if mode not in {"random", "fixed", "sequential", "manual"}:
            return
        set_setting("mode", mode)
        if mode == "fixed" and not setting("fixed_message_id"):
            items = get_messages()
            if items:
                await query.edit_message_text(
                    "Fixed mode needs a message. Choose one:",
                    reply_markup=InlineKeyboardMarkup([
                        [InlineKeyboardButton(f"#{x['id']} · {x['title'][:24]}", callback_data=f"fixed:{x['id']}")]
                        for x in items
                    ] + [[InlineKeyboardButton("⬅️ Back", callback_data="modes")]]),
                )
                return
        await query.edit_message_text(f"✅ Mode set to {mode.title()}.", reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("🎛 Change mode", callback_data="modes")],
            [InlineKeyboardButton("⬅️ Back", callback_data="home")],
        ]))
    elif data == "list":
        await show_messages(query)
    elif data.startswith("page:"):
        await show_messages(query, int(data.split(":")[1]))
    elif data.startswith("view:"):
        await show_message(query, int(data.split(":")[1]))
    elif data.startswith("fixed:"):
        message_id = int(data.split(":")[1])
        if not get_message(message_id):
            await query.answer("Message not found.", show_alert=True)
            return
        set_setting("fixed_message_id", str(message_id))
        set_setting("mode", "fixed")
        await query.edit_message_text(
            f"✅ Message #{message_id} is now your fixed template.",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("⬅️ Back to messages", callback_data="list")],
                [InlineKeyboardButton("🏠 Home", callback_data="home")],
            ]),
        )
    elif data.startswith("delete:"):
        message_id = int(data.split(":")[1])
        delete_message(message_id)
        await query.edit_message_text(
            f"🗑 Message #{message_id} deleted.",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("🗂 My messages", callback_data="list")],
                [InlineKeyboardButton("🏠 Home", callback_data="home")],
            ]),
        )
    elif data.startswith("edit:"):
        message_id = int(data.split(":")[1])
        if not get_message(message_id):
            await query.answer("Message not found.", show_alert=True)
            return
        context.user_data["editing_message_id"] = message_id
        context.user_data.pop("awaiting_template", None)
        await query.edit_message_text(
            f"Send the new formatted text for message #{message_id}.\n"
            "You can use Telegram formatting. Send /cancel to stop."
        )
    elif data == "add":
        context.user_data["awaiting_template"] = True
        context.user_data.pop("editing_message_id", None)
        await query.edit_message_text(
            "Send the message you want to save as a template.\n\n"
            "Format it in Telegram first (bold, italic, underline, quote, links, etc.). "
            "The bot will keep the formatting Telegram sends with the message.\n"
            "Send /cancel to stop."
        )
    elif data == "channel":
        context.user_data["awaiting_channel"] = True
        await query.edit_message_text(
            "Send your channel username (for example @CheersMusic) or numeric channel ID.\n"
            "The bot must already be an administrator in that channel.\n"
            "Send /cancel to stop."
        )
    elif data.startswith("choose:"):
        token = data.split(":", 1)[1]
        pending = PENDING.get(token)
        if not pending:
            await query.edit_message_text("This song is no longer waiting for a selection.")
            return
        if user.id not in all_admins():
            return
        message_id = int(context.user_data.get("unused", 0)) if False else None
        # The selected template ID is encoded after the token.
    elif data.startswith("manual:"):
        _, token, template_id = data.split(":")
        pending = PENDING.get(token)
        if not pending:
            await query.edit_message_text("This song is no longer waiting for a selection.")
            return
        await apply_template(
            context.application,
            pending["chat_id"],
            pending["message_id"],
            int(template_id),
        )
        PENDING.pop(token, None)
        await query.edit_message_text("✅ Song updated.")
    elif data == "noop":
        pass


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    await update.effective_message.reply_text("Cancelled. Use /start to open the menu.")


def entity_dicts(entities):
    return [e.to_dict() for e in (entities or [])]


async def receive_private_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    message = update.effective_message
    if not user or not message or not is_admin(user.id):
        return

    if context.user_data.get("awaiting_channel"):
        raw = (message.text or "").strip()
        context.user_data.pop("awaiting_channel", None)
        try:
            chat = await context.bot.get_chat(raw)
            member = await context.bot.get_chat_member(chat.id, context.bot.id)
            if member.status not in (ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.OWNER):
                raise ValueError("The bot is not an administrator in that channel.")
            set_setting("channel_id", str(chat.id))
            await message.reply_text(
                f"✅ Channel connected: {chat.title or chat.username or chat.id}",
                reply_markup=main_keyboard(),
            )
        except Exception as exc:
            await message.reply_text(
                f"Couldn't connect that channel: {exc}\n"
                "Check the username/ID and make sure the bot is an administrator.",
                reply_markup=main_keyboard(),
            )
        return

    if context.user_data.get("awaiting_template") or context.user_data.get("editing_message_id"):
        body = message.text or message.caption
        entities = message.entities if message.text is not None else message.caption_entities
        if not body:
            await message.reply_text("Please send text, optionally with Telegram formatting.")
            return
        title = " ".join(body.split())[:40] or "Untitled"
        packed = entity_dicts(entities)
        editing_id = context.user_data.pop("editing_message_id", None)
        if editing_id:
            update_message(editing_id, title, body, packed)
            await message.reply_text(f"✅ Message #{editing_id} updated.", reply_markup=main_keyboard())
        else:
            new_id = save_message(title, body, packed)
            await message.reply_text(f"✅ Saved as message #{new_id}.", reply_markup=main_keyboard())
        context.user_data.pop("awaiting_template", None)
        return

    # Helpful entry point: formatted text sent without pressing Add is saved too.
    if message.text or message.caption:
        body = message.text or message.caption
        entities = message.entities if message.text is not None else message.caption_entities
        new_id = save_message(" ".join(body.split())[:40] or "Untitled", body, entity_dicts(entities))
        await message.reply_text(f"✅ Saved as message #{new_id}.", reply_markup=main_keyboard())


def utf16_len(value: str) -> int:
    return len(value.encode("utf-16-le")) // 2


def build_caption(original: str, original_entities: list, template):
    body = template["body"]
    template_entities = json.loads(template["entities"] or "[]")
    separator = "\n\n" if original else ""
    combined = original + separator + body
    if len(combined) > 1024:
        return None, None
    shifted = []
    for entity in original_entities or []:
        shifted.append(entity)
    offset = utf16_len(original + separator)
    for raw in template_entities:
        item = dict(raw)
        item["offset"] = int(item.get("offset", 0)) + offset
        shifted.append(item)
    return combined, shifted


async def apply_template(application, chat_id: int, message_id: int, template_id: int):
    template = get_message(template_id)
    if not template:
        return
    try:
        original_message = await application.bot.get_chat(chat_id)
        # Fetching the channel chat does not fetch a post; channel_post is retained
        # in pending payload for manual mode, while automatic mode passes message.
    except Exception:
        pass
    # The source message object is stored in PENDING for manual mode, or supplied
    # separately by process_song. This helper uses Telegram's edit API by ID.
    pending = next(
        (v for v in PENDING.values()
         if v["chat_id"] == chat_id and v["message_id"] == message_id),
        None,
    )
    source = pending.get("message") if pending else None
    if source is None:
        # In automatic processing, source caption/entities are stored in DB cache.
        cache = SOURCE_CACHE.get((chat_id, message_id), {})
        original_caption = cache.get("caption", "")
        original_entities = cache.get("entities", [])
    else:
        original_caption = source.caption or ""
        original_entities = entity_dicts(source.caption_entities)

    combined, entities = build_caption(original_caption, original_entities, template)
    if combined is not None:
        try:
            await application.bot.edit_message_caption(
                chat_id=chat_id,
                message_id=message_id,
                caption=combined,
                caption_entities=[
                    MessageEntity.de_json(e, application.bot) for e in entities
                ],
            )
            return
        except Exception as exc:
            log.warning("Caption edit failed for %s/%s: %s", chat_id, message_id, exc)
    # Caption too long or Telegram refused the caption edit: add a reply below it.
    try:
        await application.bot.send_message(
            chat_id=chat_id,
            text=template["body"],
            entities=[
                MessageEntity.de_json(e, application.bot)
                for e in json.loads(template["entities"] or "[]")
            ],
            reply_to_message_id=message_id,
            allow_sending_without_reply=True,
        )
    except Exception:
        log.exception("Could not add template below channel post %s/%s", chat_id, message_id)


SOURCE_CACHE = {}


def is_song(message):
    if message.audio or message.video or message.voice:
        return True
    if message.document and (message.document.mime_type or "").startswith("audio/"):
        return True
    return False


async def process_song(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.channel_post
    if not message:
        return
    channel_id = setting("channel_id")
    if not channel_id or str(message.chat_id) != str(channel_id):
        return
    if not is_song(message):
        return
    if not mark_processed(message.chat_id, message.message_id):
        return

    SOURCE_CACHE[(message.chat_id, message.message_id)] = {
        "caption": message.caption or "",
        "entities": entity_dicts(message.caption_entities),
    }
    # Keep cache bounded for long-running bots.
    if len(SOURCE_CACHE) > 500:
        SOURCE_CACHE.pop(next(iter(SOURCE_CACHE)))

    items = get_messages()
    if not items:
        for admin_id in all_admins():
            try:
                await context.bot.send_message(admin_id, "A song arrived, but you have no saved templates yet.")
            except Exception:
                pass
        return

    mode = setting("mode", "random")
    if mode == "random":
        selected = random.choice(items)
        await apply_template(context.application, message.chat_id, message.message_id, selected["id"])
    elif mode == "fixed":
        fixed_id = setting("fixed_message_id")
        selected = get_message(int(fixed_id)) if fixed_id and fixed_id.isdigit() else None
        if selected:
            await apply_template(context.application, message.chat_id, message.message_id, selected["id"])
        else:
            log.warning("Fixed mode is selected but no valid fixed template is configured.")
    elif mode == "sequential":
        last_id = setting("last_sequential_id", "0")
        ids = [x["id"] for x in items]
        next_ids = [x for x in ids if x > int(last_id or 0)]
        selected_id = next_ids[0] if next_ids else ids[0]
        set_setting("last_sequential_id", str(selected_id))
        await apply_template(context.application, message.chat_id, message.message_id, selected_id)
    elif mode == "manual":
        token = uuid.uuid4().hex[:10]
        PENDING[token] = {
            "chat_id": message.chat_id,
            "message_id": message.message_id,
            "message": message,
        }
        rows = [
            [InlineKeyboardButton(f"#{x['id']} · {x['title'][:24]}", callback_data=f"manual:{token}:{x['id']}")]
            for x in items[:20]
        ]
        markup = InlineKeyboardMarkup(rows)
        delivered = False
        for admin_id in all_admins():
            try:
                await context.bot.send_message(
                    admin_id,
                    f"🎵 New song in {message.chat.title or 'Cheers'}.\nChoose the message to append:",
                    reply_markup=markup,
                )
                delivered = True
            except Exception:
                continue
        if not delivered:
            log.warning("Manual mode: no admin has started the bot in private.")


async def post_init(application):
    # Validate that a token was provided at startup.
    me = await application.bot.get_me()
    log.info("Started as @%s", me.username)


def main():
    if not TOKEN:
        raise SystemExit("BOT_TOKEN is missing. Copy .env.example to .env and add your token.")
    init_db()
    app = Application.builder().token(TOKEN).post_init(post_init).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("cancel", cancel))
    app.add_handler(CallbackQueryHandler(button_handler))
    app.add_handler(MessageHandler(
        filters.ChatType.PRIVATE & ~filters.COMMAND & (filters.TEXT | filters.CAPTION),
        receive_private_text,
    ))
    app.add_handler(MessageHandler(filters.UpdateType.CHANNEL_POST, process_song))
    log.info("Cheers Music Manager is starting…")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
