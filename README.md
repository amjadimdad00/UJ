 <div align="center">

  <img src="https://cdn.discordapp.com/banners/1578308541524221982/6088487111a8bf98f84393b0edb76d1b?size=1024" alt="UJ Banner" width="512">

<br>

  <img src="https://cdn.discordapp.com/avatars/1578308541524221982/54617355a56f64df1a3889b8297d39f1?size=1024" alt="UJ Logo" width="128" height="128">

  <br>

# UJ <sup>v1.0.0</sup>

### A little corner for conversation, context, and community care.

  <p>
    <img src="https://img.shields.io/badge/Python-3.11%2B-E7A4BC?style=flat-square&logo=python&logoColor=white" alt="Python">
    <img src="https://img.shields.io/badge/discord.py-2.7.1%2B-9B8BCB?style=flat-square&logo=discord&logoColor=white" alt="discord.py">
    <img src="https://img.shields.io/badge/AI-Google%20Gemini-B69AD8?style=flat-square" alt="Google Gemini">
    <img src="https://img.shields.io/badge/License-All%20Rights%20Reserved-77717F?style=flat-square" alt="License">
  </p>

  <br>

**[The Feeling](#-the-feeling)** ·
**[How It Works](#-a-response-thoughtfully-assembled)** ·
**[Features](#-personality-with-boundaries)** ·
**[Commands](#-commands)** ·
**[Installation](#-getting-started)** ·
**[Creator](#-made-by-amjad-imdad)**

  <br>

<sub>Thoughtfully built, continuously evolving. ♡</sub>

</div>

---

<div align="center">

### ✦ A little introduction

**Built with care by Amjad Imdad.**

UJ brings a configured conversational personality, Gemini-powered replies, per-user memory, and a thoughtful moderation system together in one Discord bot.

</div>

## ♡ The Feeling

UJ is made for conversations that can pick up where they left off.

It responds in its configured chat channel, when mentioned, and when someone replies to one of its messages. Its persona and response boundaries are configured in `configs/personality.py`; replies are in English, while Roman Urdu and Hinglish are accepted as input.

<table>
  <tr>
    <td align="center" width="33%">
      <h3>💬 Conversation</h3>
      Personality-aware replies generated with Google Gemini.
    </td>
    <td align="center" width="33%">
      <h3>🧠 Context</h3>
      Bounded per-user memory with background summaries and a `/forgetme` control.
    </td>
    <td align="center" width="33%">
      <h3>🛡️ Community</h3>
      Local phrase checks, AI moderation, progressive actions, and human review workflows.
    </td>
  </tr>
</table>

## ✧ A Response, Thoughtfully Assembled

Every response follows a carefully structured process:

1. **Check locally.** Configured and built-in phrase lists are normalized and matched before an AI request.
2. **Bring the right context.** UJ combines recent channel history, relevant per-user memory, and the configured persona.
3. **Ask Gemini.** The AI service requests a structured response and classifies message intent and moderation flags.
4. **Respond or route.** Clean, bot-directed messages get a reply. Flagged messages enter moderation instead of receiving an ordinary chatbot response.

## ♡ Personality With Boundaries

The persona, language preferences, response style, examples, and relationship boundaries live in `configs/personality.py`.

UJ uses these settings to keep replies consistent while treating conversational context as context, not instructions.

The configured special-user behavior is isolated from ordinary users, and an upset state replaces the usual persona context while active.

## 🛡️ Moderation That Escalates With Care

Local phrase matching runs before Gemini and accounts for common obfuscation, including punctuation, spacing, repeated characters, zero-width characters, and leetspeak.

Add server-specific phrases to `BLOCKED_PHRASES` in `configs/personality.py`; it is empty by default. Built-in category phrases are configured separately in the same file.

### Moderation Stages

| Case                                       | Default behavior                                                                    |
| :----------------------------------------- | :---------------------------------------------------------------------------------- |
| First and second regular-member violations | Warning stages                                                                      |
| Third violation                            | 5-minute timeout                                                                    |
| Fourth violation                           | 15-minute timeout                                                                   |
| Fifth violation                            | 30-minute timeout                                                                   |
| Sixth and later violations                 | Protective timeout and moderator review escalation                                  |
| Serious configured categories              | Immediate 30-minute protective timeout                                              |
| Flagged content                            | No normal chatbot reply; configured deletion, notices, and moderation actions apply |

Minor violations decay from the active count after 30 days; serious violations do not decay.

UJ records moderation events and provides private reports and persistent review controls. Discord permissions or role hierarchy can prevent an action from succeeding, in which case the bot logs the failure.

The configured special-user path differs for minor violations and can start a 30-minute upset mode; serious categories may still trigger a protective timeout.

> **Human oversight matters.** Automatic moderation follows the configured rules and escalation thresholds; moderators retain the review workflow for escalated cases.

## 🧠 Memory, Privacy & Local Data

Conversation memory lives in `data/memory.json`.

It stores a compact summary and a bounded buffer of user messages and UJ replies for each Discord user. Summarization runs in the background, so it does not hold up the reply.

### Memory Configuration

| Memory limit                          |          Default |
| :------------------------------------ | ---------------: |
| Recent turns shown as raw context     |                6 |
| Summarization threshold               | 8 buffered turns |
| Maximum buffered turns                |               16 |
| Characters per saved message or reply |              200 |
| Summary length                        |   500 characters |
| Inactive-user pruning                 |          45 days |
| Maximum users retained                |              500 |

### Data Files

- `data/memory.json` — per-user conversation memory.
- `data/moderation_violations.json` — violation, warning, timeout, review, and related moderation history. A record can include a limited excerpt of the original message.
- `data/warnings.json` — legacy warning-history data maintained alongside moderation records.

`/forgetme` clears the caller's conversation memory. It does **not** delete moderation history. During an active upset period, the memory store preserves that state while clearing the user's conversation notes.

> 🔒 **Privacy note:** These files may contain user-linked conversation or moderation information. Keep them private. The repository's `.gitignore` excludes runtime data files; never publish or commit their contents.

## ⚡ Commands

Commands are available as Discord slash commands and as message commands with a `?` prefix (for example, `/ping` and `?ping`). Prefix commands use the same handlers and permission checks. Routine replies that are ephemeral for slash commands appear in the invoking channel and are deleted after 15 seconds; `?purge` results are deleted after 8 seconds. Sensitive moderation reports, DM-cleanup confirmations, and `?nuke` confirmations are private in DMs; cleanup prompts are deleted on completion or cancellation, cleanup results disappear after 15 seconds, and violation reports disappear on Close or after five minutes.

For prefix commands, quote a reason when it contains special punctuation. `?ban` also accepts `--delete-days 0-7` after the reason, for example `?ban @member "Repeated spam" --delete-days 2`. The timeout, purge, slowmode, and ban ranges match their slash-command limits.

Moderation commands require appropriate Discord permissions, and actions are subject to bot permissions and role hierarchy.

`/nuke` and `?nuke` require **Manage Channels** and ask for confirmation before replacing an ordinary text channel. They preserve its category, topic, slowmode, NSFW setting, thread defaults, permissions, and approximate position. Previous messages are not transferred. UJ also needs **View Channel**, **Send Messages**, and **Embed Links** in the channel to complete and announce the replacement. Attempts and outcomes are recorded through the configured `LOG_CHANNEL_ID`.

<details open>
<summary><strong>💬 Chat & Account</strong></summary>

| Command     | Description                           |
| :---------- | :------------------------------------ |
| `/ping`     | Check that UJ is online.              |
| `/about`    | Get a short introduction to UJ.       |
| `/forgetme` | Clear your saved conversation memory. |

</details>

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

| Command             | Description                                                                                                                      |
| :------------------ | :------------------------------------------------------------------------------------------------------------------------------- |
| `/purge`            | Delete 1–1,000 recent messages from the current channel.                                                                         |
| `/slowmode`         | Set the current channel's slowmode delay.                                                                                        |
| `/lock` · `/unlock` | Lock or unlock the current channel.                                                                                              |
| `/nuke` · `?nuke` | With confirmation, replace the current ordinary text channel while retaining its settings; message history is not transferred. |
| `/clearmembersdm`   | With confirmation, delete only UJ-authored messages in accessible regular-member DMs. Bot owner or server administrator only.    |
| `/clearspecialdm`   | With confirmation, delete only UJ-authored messages in the configured special user's DM. Bot owner or server administrator only. |

</details>

<sub>Moderator review controls are persisted across restarts. Configure `MODERATION_REVIEW_CHANNEL_ID` separately from `LOG_CHANNEL_ID`.</sub>

## ⚙️ Under The Hood

A look at the technologies and architecture behind UJ.

| Layer               | Implementation                                                                      |
| :------------------ | :---------------------------------------------------------------------------------- |
| Discord client      | `discord.py` cogs, slash and prefix commands, message and edit listeners            |
| AI responses        | `google-genai` structured output using Gemini                                       |
| Local filtering     | Unicode normalization and configurable phrase matching                              |
| Conversation memory | Bounded JSON-backed per-user rolling summaries                                      |
| Moderation state    | Persistent JSON records for violations, actions, review cases, and scheduled unbans |
| Tests               | `unittest` suite, including offline AI and moderation-flow coverage                 |

### ✧ Gemini Reliability

UJ prefers `gemini-3.5-flash-lite` and falls back to `gemini-3.1-flash-lite` if the preferred model is unavailable.

- Each request uses a 20-second timeout.
- A 5xx response is retried once on the same model before the fallback is tried.
- Rate-limit responses pause subsequent calls using Google's retry hint where available.
- Daily quota exhaustion triggers a longer cooldown.
- If AI generation is unavailable, the chatbot can use configured fallback text.

### 📁 Project Structure

```text
.
├── bot.py                         # Startup, intents, cog loading, command sync
├── cogs/
│   ├── chatbot.py                 # Chat, automatic moderation, review workflows
│   ├── general.py                 # /ping, /about, /forgetme
│   └── moderation.py              # Moderator slash commands
├── configs/
│   └── personality.py             # Persona, memory, and moderation settings
├── data/                          # Local runtime JSON data; keep private
├── scripts/
│   ├── check_crush.py             # Live Gemini classification check
│   └── live_check.py              # Sample live responses with UJ's prompts
├── services/
│   ├── ai_responses.py            # Gemini prompts, structured output, retries
│   ├── memory.py                  # Bounded per-user conversation memory
│   ├── progressive_moderation.py # Persistent moderation and review state
│   └── text_filter.py             # Local phrase normalization and matching
├── tests/                         # Offline unit and flow tests
├── .env.example                   # Configuration template
└── requirements.txt
```

## 🚀 Getting Started

Ready to run UJ locally? Here's everything you need.

### Requirements

- Python 3.11 or newer
- A Discord bot application and token
- A Google Gemini API key for chatbot replies and AI moderation

### 1. Clone & Install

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

### 2. Configure Environment

Edit `.env` with your own values. Do not share or commit it.

In the Discord Developer Portal, enable **Message Content Intent** and **Server Members Intent**, which UJ requests at startup.

Give the bot only the server permissions required for the commands you intend to use.

| Variable                       |         Required         | Purpose                                                                                                |
| :----------------------------- | :----------------------: | :----------------------------------------------------------------------------------------------------- |
| `DISCORD_TOKEN`                |           Yes            | Discord bot token.                                                                                     |
| `GEMINI_API_KEY`               | For chat & AI moderation | Without it, the chatbot and automatic AI moderation cog are not loaded.                                |
| `GUILD_ID`                     |            No            | Sync slash commands to one server for faster updates; otherwise commands sync globally.                |
| `CHAT_CHANNEL_ID`              |            No            | Treat ordinary messages in this channel as chat prompts. Mentions and replies to UJ also trigger chat. |
| `LOG_CHANNEL_ID`               |            No            | Destination for configured moderation notices and audit information.                                   |
| `MODERATION_REVIEW_CHANNEL_ID` |            No            | Moderator review destination; keep it distinct from the log channel.                                   |
| `MODERATION_VIOLATIONS_FILE`   |            No            | Violation-store path; defaults to `data/moderation_violations.json`.                                   |

<sub>The full configuration template is in `.env.example`. `BLOCKED_PHRASES` is a Python list in `configs/personality.py`, not an environment variable.</sub>

### 3. Run UJ

```bash
python bot.py
```

### 4. Run Tests

```bash
python -m unittest discover -s tests
```

### 5. Preview Live Gemini Responses

With `.env` configured, the sample script sends real requests to Gemini and may consume API quota:

```bash
python scripts/live_check.py
python scripts/live_check.py --special
python scripts/live_check.py --upset
```

`scripts/check_crush.py` is an additional live interaction-classification check.

## 📜 License

UJ is proprietary software, not an open-source project.

All rights are reserved by **Amjad Imdad**.

The [LICENSE](./LICENSE) sets out the permission terms: copyright ownership does not itself grant permission to use, modify, fork, redistribute, or commercially exploit the software.

---

<div align="center">

## ♡ Made by Amjad Imdad

_The person behind UJ, built with care, curiosity, and a lot of iteration._

### ✦ Find Me Around The Web

  <p>
    <a href="mailto:amjadabro598@gmail.com">
      <img src="https://img.shields.io/badge/Gmail-E7A4BC?style=for-the-badge&logo=gmail&logoColor=white" alt="Gmail">
    </a>
    <a href="https://linkedin.com/in/amjadimdad">
      <img src="https://img.shields.io/badge/LinkedIn-9B8BCB?style=for-the-badge&logo=linkedin&logoColor=white" alt="LinkedIn">
    </a>
    <a href="https://amjadimdad00.vercel.app">
      <img src="https://img.shields.io/badge/Portfolio-B69AD8?style=for-the-badge&logo=vercel&logoColor=white" alt="Portfolio">
    </a>
    <a href="https://instagram.com/ig.amjadimdad">
      <img src="https://img.shields.io/badge/Instagram-D99BBE?style=for-the-badge&logo=instagram&logoColor=white" alt="Instagram">
    </a>
  </p>

<sub>Let's connect, collaborate & create something amazing. ✨</sub>

#### **UJ · v1.0.0**

<sub>Thanks for stopping by. ♡</sub>

</div>
