# WhatsApp Auto-Reply Agent

Answers your close contacts on WhatsApp while you are busy, in the way you text. The AI runs on your own computer with Ollama, so your chats are not sent to an AI company.

## Start

Install these once:

- [Docker Desktop](https://docs.docker.com/get-docker/)
- [Ollama](https://ollama.com/download)
- Python 3.10 or newer

Then run:

```bash
python3 start.py
```

On Windows: `python start.py`

It sets everything up, then opens the website. The first run downloads a few GB. After that it starts in seconds.

1. **Scan the QR code** with WhatsApp → Settings → Linked devices → Link a device.
2. **Contacts:** allow the people the bot may answer. Anyone who messages you appears there. Nobody gets a reply until you allow them.
3. **My style:** press *Learn from my chats*.

Keep the terminal window open. `Ctrl+C` stops the bot. WhatsApp stays linked for next time.

## Can my number get banned?

**Yes, it is possible, and no setting makes it impossible.** This project links to WhatsApp through [WAHA](https://waha.devlike.pro/), which is not an official WhatsApp product, and WhatsApp's terms do not allow unofficial automation. Use a spare number if losing yours would hurt.

The bot avoids the behaviour that gets numbers reported:

- It never starts a conversation. It only answers people who wrote first and whom you allowed.
- It ignores groups, status updates and channels.
- It sends at most 15 replies an hour per person and 150 a day in total.
- It answers a burst of messages once, and ignores messages older than 5 minutes.

The only route WhatsApp approves is its [Business Platform](https://developers.facebook.com/docs/whatsapp/). It needs a business account and a number registered there, so it does not fit a bot that answers as you on your personal number.

## What it does with a message

1. Waits 2 seconds for a follow-up, so several quick texts get one reply.
2. Drafts a reply from the recent chat and your texting style.
3. Checks it twice: fixed rules, then a second AI check.
4. Sends it, or leaves it for you under **Needs you** and alerts you on WhatsApp.

Messages about money, plans, feelings, urgency or where you are always go to you.

## Taking over

- **Type in a chat yourself** and the bot stays out of it for 10 minutes.
- **Send `PAUSE_BOT`** in the chat with yourself to stop all replies. `RESUME_BOT` turns them back on.
- The **Pause** page does the same.

## How it learns your style

It reads recent messages with the people you allowed and keeps short question and answer pairs. It skips links, numbers, passwords, money and emotional topics. Examples from one chat are never used in another. Other chats only contribute general habits, such as message length and lowercase. Replies you type later are learned too. You can delete everything it learned on the **My style** page.

You can also add your own lines to `style_examples.md`. Those are used in every chat.

Replies are in English by default. **My style** has an option to answer in your friend's language, including Hinglish, but the small default model makes more mistakes there.

## Privacy

- The panel opens only on the computer it runs on. Other devices on your network are refused.
- WhatsApp events are accepted only with a secret that `start.py` creates.
- Messages with allowed contacts are stored in the local database. For anyone else, only the name and number are stored.

## Settings

Edit `.env` and start again.

| Variable | Default | Meaning |
|---|---|---|
| `REPLY_WAIT_SECONDS` | `2` | Wait for a follow-up message before answering |
| `OWNER_TAKEOVER_MINUTES` | `10` | Stay out of a chat after you type in it |
| `RATE_LIMIT_PER_HOUR` | `15` | Replies per person per hour |
| `DAILY_REPLY_LIMIT` | `150` | Replies per 24 hours, all chats |
| `MAX_MESSAGE_AGE_SECONDS` | `300` | Do not answer messages older than this |
| `MAX_HISTORY` | `15` | Recent messages the AI sees |
| `MY_NUMBER` | empty | A second number for alerts and `PAUSE_BOT` |
| `OLLAMA_MODEL` | `qwen3:4b-instruct` | AI model |
| `OLLAMA_KEEP_ALIVE` | `30m` | Keep the model in memory, so replies start fast |
| `PORT` | `8000` | Port of the website |

## Problems

- **The QR code does not appear or stops working:** WhatsApp changes often. Run `docker compose pull`, then start again.
- **Replies are slow:** speed depends on your computer. Try a smaller model, for example `ollama pull qwen2.5:3b`, then switch to it under **Settings**.
- **Port in use:** change `PORT` in `.env`.

## Development

```
start.py             Setup and launcher
app/connect.py       QR code page
app/webhook.py       What happens with each message
app/style.py         Learning the owner's style
app/safety.py        Fixed rules for what needs the owner
app/chains.py        Calls to the AI model
app/prompts.py       Prompts
app/waha.py          WhatsApp connection (WAHA)
app/security.py      Local-only access
app/admin.py         Panel
app/database.py      PostgreSQL
```

```bash
.venv/bin/python -m unittest discover -s tests
```

## License

MIT
