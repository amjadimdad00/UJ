# UJ

<div align="center">

<img src="https://cdn.discordapp.com/banners/1578308541524221982/6088487111a8bf98f84393b0edb76d1b?size=1024" alt="UJ Banner" width="100%">

<br><br>

<img src="https://cdn.discordapp.com/avatars/1578308541524221982/54617355a56f64df1a3889b8297d39f1?size=1024" alt="UJ Logo" width="112" height="112">

# UJ <sup>v1.0.0</sup>

### A little corner for conversation, context, and community care.

<p>
<img src="https://img.shields.io/badge/Python-3.11%2B-E7A4BC?style=flat-square&logo=python&logoColor=white" alt="Python">
<img src="https://img.shields.io/badge/discord.py-2.7.1%2B-9B8BCB?style=flat-square&logo=discord&logoColor=white" alt="discord.py">
<img src="https://img.shields.io/badge/AI-Google%20Gemini-B69AD8?style=flat-square" alt="Google Gemini">
<img src="https://img.shields.io/badge/License-All%20Rights%20Reserved-77717F?style=flat-square" alt="License">
</p>

**[Features](#-features)** · **[Commands](#-commands)** · **[Getting Started](#-getting-started)** · **[Moderation](#-moderation)** · **[Privacy](#-memory--privacy)** · **[Creator](#-made-by-amjad-imdad)**

<sub>Thoughtfully built, continuously evolving. ♡</sub>

</div>

---

## ✨ Features

UJ brings a conversational personality, Gemini-powered replies, per-user memory, birthday announcements, and moderation tools together in one Discord bot.

<table>
<tr>
<td align="center" width="50%">

### 💬 Conversation

Personality-aware replies generated with Google Gemini.

</td>
<td align="center" width="50%">

### 🧠 Context

Bounded per-user conversation memory with a `/forgetme` control.

</td>
</tr>
<tr>
<td align="center" width="50%">

### 🎂 Birthdays

Members can save their birthdays and receive automatic announcements.

</td>
<td align="center" width="50%">

### 🛡️ Community

Phrase checks, AI-assisted moderation, progressive actions, and human review.

</td>
</tr>
</table>

UJ responds in its configured chat channel, when mentioned, and when someone replies to one of its messages.

Replies are generated in English. Roman Urdu and Hinglish are accepted as input.

---

## ⚡ Commands

### 💬 General & Account

| Command | Description | Access |
| :--- | :--- | :--- |
| `/ping` | Check whether UJ is online. | Everyone |
| `/about` | Get a short introduction to UJ. | Everyone |
| `/avatar` | View a user's avatar. | Everyone |
| `/forgetme` | Clear your saved conversation memory. | Everyone |

### 🎂 Birthdays

| Command | Description | Access |
| :--- | :--- | :--- |
| `/birthday` | Save or update your birthday. Without a date, view it. | Member |
| `/birthdayview` | View your saved birthday privately. | Member |
| `/birthdayremove` | Remove your birthday, with confirmation. | Member |
| `/birthdayset` | Set or update another member's birthday. | Staff |
| `/birthdaytest` | Post a test announcement in the current channel without recording a birthday. | Staff |
| `/birthdaydisable` | Toggle automatic birthday announcements on or off. | Staff |

<sub>Staff means the server owner, configured special user, or a member with Administrator, Moderate Members, or Manage Server permissions. The birth year is optional.</sub>

### 🛡️ Member Moderation

| Command | Description | Required Permission |
| :--- | :--- | :--- |
| `/kick` | Kick a member. | Kick Members |
| `/ban` | Ban a user, with an optional message-deletion period. | Ban Members |
| `/unban` | Unban a user by Discord ID. | Ban Members |
| `/timeout` | Apply a timeout of up to 28 days. | Moderate Members |
| `/cleartimeout` | Remove a member's timeout. | Moderate Members |
| `/mute` · `/unmute` | Mute or unmute a member in voice chat. | Mute Members |
| `/warn` | Issue and record a manual warning. | Moderate Members |
| `/violations` | View a member's moderation history privately. | Authorized Staff |
| `/clearviolations` | Reset active warnings and violations while retaining audit history. | Moderate Members |
| `/requestfurtherreview` | Refer an existing case for private review. A request alone takes no action. | Authorized Staff |

### ⚙️ Channel & Maintenance

| Command | Description | Required Permission |
| :--- | :--- | :--- |
| `/purge` | Delete 1–1,000 recent messages from the current channel. | Manage Messages |
| `/slowmode` | Set the current channel's slowmode delay. | Manage Channels |
| `/lock` · `/unlock` | Lock or unlock the current channel. | Manage Roles |
| `/nuke` | Replace the current text channel after confirmation. | Manage Channels |
| `/role` | Manage server roles. | Manage Roles |
| `/clearmembersdm` | Delete UJ-authored messages in accessible member DMs. | Server Admin / Bot Owner |
| `/clearspecialdm` | Delete UJ-authored messages in the special user's DM. | Server Admin / Bot Owner |

### 📝 Embed Management

| Command | Description |
| :--- | :--- |
| `/embed` | Create an embed. Attach a `.json` file to import one. |
| `/embedpreview` | Preview a saved embed. |
| `/embedsend` | Send a saved or prepared embed. |
| `/embedlist` | View saved embed keys. |
| `/embeddelete` | Delete a saved embed. |

Embed commands require Manage Messages. The bot also needs the relevant sending and embedding permissions in the destination channel.

### Command Behaviour

- Chat, moderation, and maintenance commands support the `?` prefix through shared handlers where registered.
- Slash-command replies that are configured as ephemeral appear in the invoking channel and are deleted after 15 seconds.
- `?purge` results are deleted after 8 seconds.
- Sensitive moderation reports, DM-cleanup confirmations, and `?nuke` confirmations are handled privately in DMs.
- Cleanup prompts are deleted on completion or cancellation. Cleanup results disappear after 15 seconds.
- Violation reports disappear when closed or after five minutes.
- Quote reasons containing special punctuation.
- `?ban` supports `--delete-days 0-7` after the reason.

Example:

```text
?ban @member "Repeated spam" --delete-days 2
```

All moderation commands remain subject to Discord permissions and role hierarchy.

**About `/nuke`:**

The command requires Manage Channels and confirmation. It replaces the current text channel while preserving its category, topic, slowmode, NSFW setting, thread defaults, permissions, and approximate position. Message history is not transferred.

UJ also needs View Channel, Send Messages, and Embed Links permissions. Attempts and outcomes are recorded through `LOG_CHANNEL_ID`.

---

## 🚀 Getting Started

### Requirements

- Python 3.11+
- A Discord bot token
- A Google Gemini API key for chatbot and AI-assisted moderation features

### 1. Clone the Repository

```bash
git clone <repository-url>
cd UJ
```

### 2. Create a Virtual Environment

**Windows PowerShell**

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
```

**macOS / Linux**

```bash
python3.11 -m venv .venv
source .venv/bin/activate
```

### 3. Install Dependencies

```bash
python -m pip install -r requirements.txt
```

For development and testing:

```bash
python -m pip install -r requirements-dev.txt
```

### 4. Configure Environment Variables

Create your environment file:

**Windows PowerShell**

```powershell
Copy-Item .env.example .env
```

**macOS / Linux**

```bash
cp .env.example .env
```

Configure the following variables:

| Variable | Required | Purpose |
| :--- | :---: | :--- |
| `DISCORD_TOKEN` | Yes | Discord bot token. |
| `GEMINI_API_KEY` | Optional | Enables Gemini-powered chat and AI-assisted moderation. |
| `GUILD_ID` | No | Sync slash commands to one server instead of globally. |
| `CHAT_CHANNEL_ID` | No | Channel where ordinary messages are treated as chat prompts. |
| `LOG_CHANNEL_ID` | No | Moderation notices and audit information. |
| `MODERATION_REVIEW_CHANNEL_ID` | No | Destination for moderator review requests. Keep it distinct from the log channel. |
| `MODERATION_VIOLATIONS_FILE` | No | Violation-store path. Defaults to `data/moderation_violations.json`. |
| `BIRTHDAY_CHANNEL_ID` | No | Channel for automatic birthday announcements. |
| `BIRTHDAY_TIMEZONE` | No | Birthday announcement timezone. Defaults to `Asia/Karachi`. |

**Important:**

- Never share your `.env` file.
- Never commit tokens or API keys.
- Enable Message Content Intent and Server Members Intent in the Discord Developer Portal.
- Without `GEMINI_API_KEY`, the chatbot and AI-assisted moderation cog are not loaded.

### 5. Run UJ

```bash
python bot.py
```

### 6. Run Tests

```bash
python -m unittest discover -s tests
```

For the development test suite:

```bash
python -m compileall -q .
pytest -q
```

---

## 🛡️ Moderation

UJ uses a layered moderation system combining local phrase matching, AI-assisted classification, progressive enforcement, and human review.

### Detection System

Local phrase matching runs before Gemini and accounts for:

- Punctuation and spacing variations.
- Repeated characters.
- Zero-width characters.
- Common leetspeak substitutions.

Server-specific phrases can be configured through `BLOCKED_PHRASES` in `configs/personality.py`. It is empty by default.

### Progressive Moderation

| Violation | Default Behaviour |
| :--- | :--- |
| 1st and 2nd | Warning stages |
| 3rd | 5-minute timeout |
| 4th | 15-minute timeout |
| 5th | 30-minute timeout |
| 6th and later | Protective timeout and moderator review escalation |
| Serious configured categories | Immediate 30-minute protective timeout |

### Additional Behaviour

- Flagged content receives no normal chatbot reply.
- Configured deletion, notices, and moderation actions are applied.
- Minor violations decay after 30 days.
- Serious violations do not decay.
- The special-user moderation path differs for minor violations and can start a 30-minute upset mode.
- Review controls persist across restarts.
- Missing permissions or role hierarchy restrictions can prevent an action. UJ logs such failures.

> **Human oversight matters.** Automated moderation is designed to support the community, not replace moderators. Escalated cases retain a human review workflow.

---

## 🧠 Memory & Privacy

UJ stores runtime information locally using JSON files.

| File | Contents |
| :--- | :--- |
| `data/memory.json` | Per-user conversation memory. |
| `data/birthdays.json` | Saved birthdays (day, month, optional year). |
| `data/moderation_violations.json` | Moderation history, which can include a limited message excerpt. |
| `data/warnings.json` | Legacy warning history. |

### Memory Controls

- `/forgetme` clears your saved conversation memory.
- It does not delete moderation history.
- An active upset state is preserved.
- `/birthdayremove` deletes your saved birthday.

### Memory Limits

| Limit | Default |
| :--- | :--- |
| Recent turns shown as raw context | 6 |
| Summarization threshold | 8 buffered turns |
| Maximum buffered turns | 16 |
| Characters per saved message or reply | 200 |
| Summary length | 500 characters |
| Inactive-user pruning | 45 days |
| Maximum users retained | 500 |

> 🔒 These files contain user-linked information. Keep them private, exclude them from version control, and restrict access to authorized operators.

---

## 🔧 Under The Hood

### Architecture

UJ follows a Cog-based architecture using `discord.py`.

- **Cogs:** Discord commands, event listeners, and interactive workflows.
- **Services:** Reusable business logic, AI integrations, moderation, and persistence.
- **Configs:** Personality settings, memory limits, and moderation configuration.
- **Data:** Local JSON-based runtime storage.
- **Tests:** Unit tests and lifecycle checks.

### Project Structure

```text
UJ/
├── bot.py                     # loads every cogs/*.py file and syncs slash commands
├── cogs/                      # Discord layer: slash commands, listeners, views
│   ├── avatar.py              # /avatar
│   ├── birthday.py            # /birthday* commands and daily announcements
│   ├── chatbot.py             # chat replies, moderation review views, /requestfurtherreview
│   ├── embeds.py              # /embed* commands
│   ├── general.py             # /ping, /about, /forgetme
│   ├── greeting.py            # welcome and goodbye messages
│   ├── moderation.py          # moderation, purge, slowmode, lock, nuke, DM cleanup
│   └── roles.py               # /role
├── configs/
│   └── personality.py         # persona, rules, limits (edit with care)
├── services/                  # logic and storage, no slash-command decorators
│   ├── ai_responses.py
│   ├── birthday.py
│   ├── guild_settings.py
│   ├── memory.py
│   ├── prefix_commands.py     # ?command support that reuses slash handlers
│   ├── progressive_moderation.py
│   ├── saved_embeds.py
│   └── text_filter.py
├── data/                      # runtime JSON files (not in version control)
├── tests/
├── .env.example
├── requirements.txt
└── requirements-dev.txt
```

### How a Response Is Assembled

1. **Local checks:** Incoming messages are normalized and checked against configured phrase lists.
2. **Context preparation:** Recent channel history, per-user memory, and personality settings are combined.
3. **AI processing:** Gemini receives the structured prompt and classifies the message.
4. **Response routing:** Clean messages receive a chatbot response, while flagged messages enter the moderation workflow.

The persona and behavioural boundaries are configured in `configs/personality.py`. Conversation context is treated as context, not as instructions.

### Gemini Reliability

UJ includes several reliability measures for Gemini requests:

- Prefers `gemini-3.5-flash-lite`.
- Falls back to `gemini-3.1-flash-lite`.
- Uses a 20-second timeout per request.
- Retries once after a 5xx response before fallback.
- Handles rate limits using Google's retry hints.
- Applies longer cooldowns when daily quota is exhausted.
- Supports configured fallback text when generation is unavailable.

### Data & Backups

UJ currently uses JSON-based persistence rather than a relational database.

Runtime files are created automatically under `data/` and are intentionally excluded from release archives.

**Before deploying an update:**

1. Back up the entire `data/` directory.
2. Preserve existing JSON files.
3. Update the application files and dependencies.
4. Restart UJ and verify its functionality.

Do not delete or replace existing runtime data during upgrades.

### Development Checks

Install development dependencies:

```bash
python -m pip install -r requirements-dev.txt
```

Run the checks:

```bash
python -m compileall -q .
pytest -q
```

The full test suite requires the runtime dependencies. Environments without `discord.py` or `google-genai` may be unable to collect all tests.

---

## 📜 License

UJ is proprietary software, not open source.

All rights are reserved by **Amjad Imdad**. See [LICENSE](./LICENSE) for permission terms.

Copyright ownership does not itself grant permission to use, modify, fork, redistribute, or commercially exploit the software.

---

<div align="center">

## ♡ Made by Amjad Imdad

*The person behind UJ, built with care, curiosity, and a lot of iteration.*

<p>
<a href="mailto:amjadabro598@gmail.com"><img src="https://img.shields.io/badge/Gmail-E7A4BC?style=for-the-badge&logo=gmail&logoColor=white" alt="Gmail"></a>
<a href="https://linkedin.com/in/amjadimdad"><img src="https://img.shields.io/badge/LinkedIn-9B8BCB?style=for-the-badge&logo=linkedin&logoColor=white" alt="LinkedIn"></a>
<a href="https://amjadimdad00.vercel.app"><img src="https://img.shields.io/badge/Portfolio-B69AD8?style=for-the-badge&logo=vercel&logoColor=white" alt="Portfolio"></a>
<a href="https://instagram.com/ig.amjadimdad"><img src="https://img.shields.io/badge/Instagram-D99BBE?style=for-the-badge&logo=instagram&logoColor=white" alt="Instagram"></a>
</p>

<sub>Thanks for stopping by. ♡</sub>

</div>