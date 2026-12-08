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

**[Features](#-features)** ·
**[Commands](#-commands)** ·
**[Getting Started](#-getting-started)** ·
**[Moderation](#%EF%B8%8F-moderation)** ·
**[Privacy](#-memory--privacy)** ·
**[Creator](#-made-by-amjad-imdad)**

<sub>Thoughtfully built, continuously evolving. ♡</sub>

</div>

---

## ✨ Features

UJ brings a conversational personality, Gemini-powered replies, per-user memory, birthdays, and moderation together in one Discord bot.

<table>
  <tr>
    <td align="center" width="50%">
      <h3>💬 Conversation</h3>
      Personality-aware replies generated with Google Gemini.
    </td>
    <td align="center" width="50%">
      <h3>🧠 Context</h3>
      Bounded per-user memory with a <code>/forgetme</code> control.
    </td>
  </tr>
  <tr>
    <td align="center" width="50%">
      <h3>🎂 Birthdays</h3>
      Members save their birthday, with automatic announcements.
    </td>
    <td align="center" width="50%">
      <h3>🛡️ Community</h3>
      Phrase checks, AI moderation, progressive actions, and human review.
    </td>
  </tr>
</table>

UJ responds in its configured chat channel, when mentioned, and when someone replies to one of its messages. Replies are in English; Roman Urdu and Hinglish are accepted as input.

## ⚡ Commands

### 💬 Chat & Account

| Command     | Description                           |
| :---------- | :------------------------------------ |
| `/ping`     | Check that UJ is online.              |
| `/about`    | Get a short introduction to UJ.       |
| `/forgetme` | Clear your saved conversation memory. |

### 🎂 Birthdays

| Command            | Who    | Description                                                    |
| :----------------- | :----- | :------------------------------------------------------------- |
| `/birthday`        | Member | Save or update your birthday. Without a date, view it.         |
| `/birthdayview`    | Member | View your saved birthday privately.                            |
| `/birthdayremove`  | Member | Remove your birthday, with confirmation.                       |
| `/birthdayset`     | Staff  | Set or update another member's birthday.                       |
| `/birthdaytest`    | Staff  | Post a test announcement in the current channel. Not recorded. |
| `/birthdaydisable` | Staff  | Toggle automatic announcements on or off.                      |

<sub><strong>Staff</strong> means the server owner, or a member with Administrator, Moderate Members, or Manage Server. Birthday commands are slash commands. The birth year is optional.</sub>

<details>
<summary><strong>🛡️ Member Moderation</strong></summary>

| Command                 | Description                                                                 |
| :---------------------- | :-------------------------------------------------------------------------- |
| `/kick`                 | Kick a member.                                                              |
| `/ban`                  | Ban a user, with an optional message-deletion period.                       |
| `/unban`                | Unban a user by Discord ID.                                                 |
| `/timeout`              | Apply a timeout of up to 28 days.                                           |
| `/cleartimeout`         | Remove a member's timeout.                                                  |
| `/mute` · `/unmute`     | Mute or unmute a member in voice chat.                                      |
| `/warn`                 | Issue and record a manual warning.                                          |
| `/violations`           | View a member's moderation history privately.                               |
| `/clearviolations`      | Reset active warnings and violations while retaining audit history.         |
| `/requestfurtherreview` | Refer an existing case for private review; a request alone takes no action. |

</details>

<details>
<summary><strong>⚙️ Channel & Maintenance</strong></summary>

| Command             | Description                                                                                   |
| :------------------ | :-------------------------------------------------------------------------------------------- |
| `/purge`            | Delete 1–1,000 recent messages from the current channel.                                      |
| `/slowmode`         | Set the current channel's slowmode delay.                                                     |
| `/lock` · `/unlock` | Lock or unlock the current channel.                                                           |
| `/nuke`             | With confirmation, replace the current text channel. Message history is not transferred.      |
| `/clearmembersdm`   | Delete UJ-authored messages in accessible member DMs. Bot owner or server administrator only. |
| `/clearspecialdm`   | Delete UJ-authored messages in the special user's DM. Bot owner or server administrator only. |

</details>

<details>
<summary><strong>📖 Prefix commands & command behaviour</strong></summary>

<br>

- Chat, moderation, and maintenance commands also work with a `?` prefix (for example, `?ping`), using the same handlers and permission checks.
- Routine replies that are ephemeral for slash commands appear in the invoking channel and are deleted after 15 seconds. `?purge` results are deleted after 8 seconds.
- Sensitive moderation reports, DM-cleanup confirmations, and `?nuke` confirmations are private in DMs. Cleanup prompts are deleted on completion or cancellation, cleanup results disappear after 15 seconds, and violation reports disappear on Close or after five minutes.
- Quote a reason when it contains special punctuation. `?ban` also accepts `--delete-days 0-7` after the reason: `?ban @member "Repeated spam" --delete-days 2`.
- The timeout, purge, slowmode, and ban ranges match their slash-command limits.
- Moderation commands require the appropriate Discord permissions and are subject to role hierarchy.

**About `nuke`:** it requires **Manage Channels** and preserves category, topic, slowmode, NSFW setting, thread defaults, permissions, and approximate position. UJ also needs **View Channel**, **Send Messages**, and **Embed Links**. Attempts and outcomes are recorded through `LOG_CHANNEL_ID`.

</details>

## 🚀 Getting Started

**You need:** Python 3.11+, a Discord bot token, and a Google Gemini API key.

### 1. Install

**Windows PowerShell**

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

**macOS / Linux**

```bash
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
```

### 2. Configure

Edit `.env` with your own values. Do not share or commit it. In the Discord Developer Portal, enable **Message Content Intent** and **Server Members Intent**.

| Variable                       |     Required      | Purpose                                                                 |
| :----------------------------- | :---------------: | :---------------------------------------------------------------------- |
| `DISCORD_TOKEN`                |        Yes        | Discord bot token.                                                      |
| `GEMINI_API_KEY`               | For chat & AI mod | Without it, the chatbot and automatic AI moderation cog are not loaded. |
| `GUILD_ID`                     |        No         | Sync slash commands to one server; otherwise they sync globally.        |
| `CHAT_CHANNEL_ID`              |        No         | Treat ordinary messages in this channel as chat prompts.                |
| `LOG_CHANNEL_ID`               |        No         | Moderation notices and audit information.                               |
| `MODERATION_REVIEW_CHANNEL_ID` |        No         | Moderator review destination; keep it distinct from the log channel.    |
| `MODERATION_VIOLATIONS_FILE`   |        No         | Violation-store path; defaults to `data/moderation_violations.json`.    |
| `BIRTHDAY_TIMEZONE`            |        No         | Timezone for birthday announcements; defaults to `Asia/Karachi`.        |

### 3. Run & Test

```bash
python bot.py
python -m unittest discover -s tests
```

## 🛡️ Moderation

Local phrase matching runs before Gemini and accounts for punctuation, spacing, repeated characters, zero-width characters, and leetspeak. Add server-specific phrases to `BLOCKED_PHRASES` in `configs/personality.py` (empty by default).

| Case                          | Default behaviour                                  |
| :---------------------------- | :------------------------------------------------- |
| 1st and 2nd violations        | Warning stages                                     |
| 3rd violation                 | 5-minute timeout                                   |
| 4th violation                 | 15-minute timeout                                  |
| 5th violation                 | 30-minute timeout                                  |
| 6th and later                 | Protective timeout and moderator review escalation |
| Serious configured categories | Immediate 30-minute protective timeout             |

- Flagged content gets no normal chatbot reply; configured deletion, notices, and actions apply.
- Minor violations decay after 30 days; serious violations do not.
- The special-user path differs for minor violations and can start a 30-minute upset mode.
- Review controls persist across restarts. Missing permissions or role hierarchy can block an action, and the bot logs the failure.

> **Human oversight matters.** Moderators retain the review workflow for escalated cases.

## 🧠 Memory & Privacy

| File                              | Contents                                                         |
| :-------------------------------- | :--------------------------------------------------------------- |
| `data/memory.json`                | Per-user conversation memory.                                    |
| `data/birthdays.json`             | Saved birthdays (day, month, optional year).                     |
| `data/moderation_violations.json` | Moderation history, which can include a limited message excerpt. |
| `data/warnings.json`              | Legacy warning history.                                          |

- `/forgetme` clears your conversation memory. It does **not** delete moderation history. An active upset state is preserved.
- `/birthdayremove` deletes your saved birthday.

> 🔒 These files contain user-linked information. Keep them private and never commit them.

<details>
<summary><strong>Memory limits</strong></summary>

| Limit                                 |          Default |
| :------------------------------------ | ---------------: |
| Recent turns shown as raw context     |                6 |
| Summarization threshold               | 8 buffered turns |
| Maximum buffered turns                |               16 |
| Characters per saved message or reply |              200 |
| Summary length                        |   500 characters |
| Inactive-user pruning                 |          45 days |
| Maximum users retained                |              500 |

</details>

## 🔧 Under The Hood

<details>
<summary><strong>How a response is assembled</strong></summary>

<br>

1. **Check locally.** Phrase lists are normalized and matched before an AI request.
2. **Bring context.** Recent channel history, per-user memory, and the persona are combined.
3. **Ask Gemini.** A structured response classifies intent and moderation flags.
4. **Respond or route.** Clean messages get a reply; flagged messages enter moderation.

The persona and boundaries live in `configs/personality.py`. Conversation context is treated as context, not instructions.

</details>

<details>
<summary><strong>Gemini reliability</strong></summary>

<br>

- Prefers `gemini-3.5-flash-lite`, falling back to `gemini-3.1-flash-lite`.
- 20-second timeout per request; one retry on a 5xx response before fallback.
- Rate limits pause calls using Google's retry hint; daily quota exhaustion triggers a longer cooldown.
- Configured fallback text can be used if generation is unavailable.

</details>

<details>
<summary><strong>Project structure</strong></summary>

```text
.
├── bot.py                         # Startup, intents, cog loading, command sync
├── cogs/
│   ├── birthday.py                # Birthday commands and scheduler startup
│   ├── avatar.py                  # User avatar url
│   ├── chatbot.py                 # Chat, automatic moderation, review workflows
│   ├── general.py                 # /ping, /about, /forgetme
│   └── moderation.py              # Moderator commands
├── configs/
│   └── personality.py             # Persona, memory, and moderation settings
├── data/                          # Local runtime JSON data; keep private
├── services/
│   ├── ai_responses.py            # Gemini prompts, structured output, retries
│   ├── birthday.py                # Birthday storage, scheduler, announcements
│   ├── memory.py                  # Per-user conversation memory
│   ├── prefix_commands.py         # ? Prefix of every command
│   ├── progressive_moderation.py  # Moderation and review state
│   └── text_filter.py             # Phrase normalization and matching
├── tests/                         # Offline unit and flow tests
├── .env.example
└── requirements.txt
```

</details>

## 📜 License

UJ is proprietary software, not open source. All rights are reserved by **Amjad Imdad**. See [LICENSE](./LICENSE) for permission terms: copyright ownership does not itself grant permission to use, modify, fork, redistribute, or commercially exploit the software.

---

<div align="center">

## ♡ Made by Amjad Imdad

_The person behind UJ, built with care, curiosity, and a lot of iteration._

<p>
  <a href="mailto:amjadabro598@gmail.com"><img src="https://img.shields.io/badge/Gmail-E7A4BC?style=for-the-badge&logo=gmail&logoColor=white" alt="Gmail"></a>
  <a href="https://linkedin.com/in/amjadimdad"><img src="https://img.shields.io/badge/LinkedIn-9B8BCB?style=for-the-badge&logo=linkedin&logoColor=white" alt="LinkedIn"></a>
  <a href="https://amjadimdad00.vercel.app"><img src="https://img.shields.io/badge/Portfolio-B69AD8?style=for-the-badge&logo=vercel&logoColor=white" alt="Portfolio"></a>
  <a href="https://instagram.com/ig.amjadimdad"><img src="https://img.shields.io/badge/Instagram-D99BBE?style=for-the-badge&logo=instagram&logoColor=white" alt="Instagram"></a>
</p>

<sub>Thanks for stopping by. ♡</sub>

</div>
