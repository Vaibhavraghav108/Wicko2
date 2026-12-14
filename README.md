# WhatsApp Auto-Reply Agent

Answers your close contacts on WhatsApp while you are busy, in the way you text. Scan a QR code, choose who it may answer, and take over whenever you like.

The AI runs on your own computer with [Ollama](https://ollama.com), so your chats are not sent to an AI company.

![Page with a QR code to connect WhatsApp](docs/images/connect.png)

> [!WARNING]
> This uses an unofficial connection to WhatsApp, which can get a number restricted or banned. Try it with a spare number first. [More about the risk](#can-my-number-get-banned)

## What it does

- **Texts like you.** Learns your tone from chats you already had.
- **Answers only people you allow.** It never starts a conversation.
- **Leaves important things to you.** Money, plans, feelings and "where are you" wait for your answer.
- **Steps aside.** Type in a chat yourself and the bot stays out of it for 10 minutes.
- **Stops instantly.** Send `PAUSE_BOT` from your phone.

## Install

You need about 10 GB of free disk space and 8 GB of memory or more. No graphics card is needed.

**1. Install these three programs**

| Program | Check that it works |
|---|---|
| [Docker Desktop](https://docs.docker.com/get-docker/) | `docker --version` |
| [Ollama](https://ollama.com/download) | `ollama --version` |
| [Python 3.10 or newer](https://www.python.org/downloads/) | `python3 --version` |

On Ubuntu or Debian, also run `sudo apt install python3-venv`.

**2. Download this project**

```bash
git clone https://github.com/Vaibhavraghav108/Wicko2.git
cd Wicko2
```

**3. Start it**

```bash
python3 start.py
```

On Windows, use `python start.py`.

This creates the settings and passwords, downloads what is missing, and opens http://localhost:8000. The first start downloads a few GB, so give it some time. Later starts take seconds.

Keep the terminal window open while you use the bot. `Ctrl+C` stops it. WhatsApp stays linked for next time.

## Set it up

### 1. Connect WhatsApp

On your phone, open WhatsApp → **Settings** → **Linked devices** → **Link a device**, and scan the code on the page. If the code expires, press **Get a new code**.

### 2. Choose who it may answer

Open **Contacts** and allow people. Anyone who messages you appears there too. Nobody gets a reply until you allow them.

![Contacts page with allowed people and one unknown sender](docs/images/contacts.png)

### 3. Teach it your style

Open **My style** and press **Learn from my chats**. You can also choose the reply language there.

![My style page](docs/images/my-style.png)

### 4. Check that it is on

The dashboard shows what is ready and what is missing. Ask a friend you allowed to text you "what's up".

![Dashboard with every step done](docs/images/dashboard.png)

## Messages that need you

When the bot should not answer alone, it writes a draft, alerts you on WhatsApp and waits. Open **Needs you** to edit and send the draft, or dismiss it.

![List of messages waiting for an answer](docs/images/needs-you.png)

*Screenshots show demo data.*

## Can my number get banned?

**Yes, it is possible, and no setting makes it impossible.** This project links to WhatsApp through [WAHA](https://waha.devlike.pro/), which is not an official WhatsApp product, and WhatsApp's terms do not allow unofficial automation. Use a spare number if losing yours would hurt.

The bot avoids the behaviour that gets numbers reported:

- It never starts a conversation. It only answers people who wrote first and whom you allowed.
- It ignores groups, status updates and channels.
- It sends at most 15 replies an hour per person and 150 a day in total.
- It answers a burst of messages once, and ignores messages older than 5 minutes.

The only route WhatsApp approves is its [Business Platform](https://developers.facebook.com/docs/whatsapp/). It needs a business account and a number registered there, so it does not fit a bot that answers as you on your personal number.

## How it works

```mermaid
flowchart LR
    A[Message arrives] --> B{Person allowed?}
    B -- no --> X[Ignored]
    B -- yes --> C[Wait 2 s for more texts]
    C --> D[Local AI writes a draft]
    D --> E{Fixed rules and<br>AI safety check}
    E -- fine --> F[Reply is sent]
    E -- unsure --> G[Needs you]
```

Right before sending, it checks again that you have not paused the bot or answered yourself. On a laptop without a graphics card, a reply takes about 5 to 6 seconds.

The small AI model still says odd or untrue things sometimes. Start with one or two close friends.

## Taking over

- **Type in a chat yourself** and the bot stays out of it for 10 minutes.
- **Send `PAUSE_BOT`** in the chat with yourself to stop all replies. `RESUME_BOT` turns them back on.
- The **Pause** page does the same.

## How it learns your style

It reads recent messages with the people you allowed and keeps short question and answer pairs. It skips links, numbers, passwords, money and emotional topics. Examples from one chat are never used in another. Other chats only contribute general habits, such as message length and lowercase. Replies you type later are learned too. You can delete everything it learned on the **My style** page.

You can also add your own lines to `style_examples.md`. Those are used in every chat.

Replies are in English by default. **My style** has an option to answer in your friend's language, including Hinglish, but the small default model makes more mistakes there.

## Privacy and security

- The panel opens only on the computer it runs on. Other devices on your network are refused.
- WhatsApp events are accepted only with a secret that `start.py` creates.
- Messages with allowed contacts are stored, unencrypted, in a database on your computer. For anyone else, only the name and number are stored.
- **Never share or upload `.env` or the `sessions` folder.** Whoever has `sessions` may be able to use your linked WhatsApp. Git ignores both.

If you think someone got in, open WhatsApp on your phone → **Linked devices** and log the bot out.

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
- **`Docker is not running`:** open Docker Desktop, wait until it is ready and start again.
- **The bot does not answer:** check the dashboard, then whether you typed in that chat in the last 10 minutes. The terminal window shows errors.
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
