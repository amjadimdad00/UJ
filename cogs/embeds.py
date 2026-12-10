"""Embeds.

/embed                       quick form: title, description, color, image, footer
/embedpreview key            show a saved embed to you only
/embedsend key [channel]     post a saved embed anywhere
/embedlist                   list saved keys
/embeddelete key             delete a saved embed

Prefix versions: ?embed (attach a .json file to import), ?embedpreview, ?embedsend, ?embedlist, ?embeddelete.
Inside saved embeds you can write {server} (server name) and {count} (member number);
they are filled in when the embed is posted.
"""


import json
import logging
from urllib.parse import urlparse

import discord
from discord import app_commands
from discord.ext import commands

from services.saved_embeds import normalize_key

log = logging.getLogger("bot.embeds")

DEFAULT_COLOR = 0xFF69B4
NO_MENTIONS = discord.AllowedMentions.none()

MAX_JSON_LENGTH = 8000
MAX_FIELDS = 25
MAX_EMBED_LENGTH = 6000

LIMITS = {
    "title": 256,
    "description": 4096,
    "field_name": 256,
    "field_value": 1024,
    "footer": 2048,
    "author": 256,
}


# =============================================================================
# VALIDATION HELPERS
# =============================================================================

def parse_color(value) -> int | None:
    """Accept Discord color integers or HEX strings."""

    if value is None or value == "":
        return DEFAULT_COLOR

    if isinstance(value, bool):
        return None

    if isinstance(value, int):
        return value if 0 <= value <= 0xFFFFFF else None

    if isinstance(value, str):
        cleaned = value.strip().lower()
        cleaned = cleaned.removeprefix("#").removeprefix("0x")

        if (
            len(cleaned) == 6
            and all(char in "0123456789abcdef" for char in cleaned)
        ):
            return int(cleaned, 16)

    return None


def is_web_url(value) -> bool:
    if not isinstance(value, str):
        return False

    try:
        parsed = urlparse(value.strip())
        return (
            parsed.scheme in ("http", "https")
            and bool(parsed.netloc)
        )
    except ValueError:
        return False


def _as_dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def _text(value, limit: int, label: str) -> str:
    if value is None:
        return ""

    if not isinstance(value, str):
        raise ValueError(f"{label} must be text.")

    value = value.strip()

    if len(value) > limit:
        raise ValueError(
            f"{label} cannot exceed {limit} characters."
        )

    return value


def _url(value, label: str) -> str:
    if value in (None, ""):
        return ""

    if not is_web_url(value):
        raise ValueError(
            f"{label} must be a valid HTTP or HTTPS URL."
        )

    return value.strip()


def _parse_modal_settings(
    raw: str,
    allowed_keys: set[str],
    repeatable: set[str] = frozenset(),
):
    options = {}
    repeated = {}

    for line_number, line in enumerate(raw.splitlines(), start=1):
        line = line.strip()

        if not line:
            continue

        if ":" not in line:
            raise ValueError(
                f"Invalid setting on line {line_number}. "
                "Use `Setting: value`."
            )

        key, value = line.split(":", 1)

        key = (
            key.strip()
            .lower()
            .replace("_", " ")
            .replace("-", " ")
        )

        value = value.strip()

        if key not in allowed_keys:
            raise ValueError(f"Unknown setting: `{key}`.")

        if key in repeatable:
            repeated.setdefault(key, []).append(value)
        else:
            if key in options:
                raise ValueError(
                    f"Specify `{key}` only once."
                )

            options[key] = value

    return options, repeated


def _validate_total_length(data: dict) -> None:
    """Validate Discord's total embed character limit."""

    author = _as_dict(data.get("author"))
    footer = data.get("footer") or {}

    if isinstance(footer, str):
        footer = {"text": footer}

    total = (
        len(data.get("title", ""))
        + len(data.get("description", ""))
        + len(author.get("name", ""))
        + len(footer.get("text", ""))
        + sum(
            len(field["name"]) + len(field["value"])
            for field in data.get("fields", [])
        )
    )

    if total > MAX_EMBED_LENGTH:
        raise ValueError(
            "The total embed content exceeds Discord's "
            "6000-character limit."
        )


# =============================================================================
# JSON VALIDATION
# =============================================================================

def clean_embed_json(raw: str) -> dict:
    """Validate Discord embed JSON and return normalized saved data."""

    if not isinstance(raw, str):
        raise ValueError("JSON content must be text.")

    if len(raw.encode("utf-8")) > MAX_JSON_LENGTH:
        raise ValueError(
            f"The JSON file cannot exceed {MAX_JSON_LENGTH} bytes."
        )

    try:
        data = json.loads(raw)

    except json.JSONDecodeError as error:
        raise ValueError(
            f"Invalid JSON: {error.msg}."
        ) from error

    if not isinstance(data, dict):
        raise ValueError(
            "The JSON must be a single embed object."
        )

    author = _as_dict(data.get("author"))
    footer = _as_dict(data.get("footer"))
    image = _as_dict(data.get("image"))
    thumbnail = _as_dict(data.get("thumbnail"))

    raw_fields = data.get("fields") or []

    if not isinstance(raw_fields, list):
        raise ValueError("Fields must be a JSON array.")

    if len(raw_fields) > MAX_FIELDS:
        raise ValueError(
            f"Use a maximum of {MAX_FIELDS} fields."
        )

    fields = []

    for item in raw_fields:
        if not isinstance(item, dict):
            raise ValueError("Every field must be an object.")

        name = _text(
            item.get("name"),
            LIMITS["field_name"],
            "Field name",
        )

        value = _text(
            item.get("value"),
            LIMITS["field_value"],
            "Field value",
        )

        if not name or not value:
            raise ValueError(
                "Every field needs both a name and a value."
            )

        inline = item.get("inline", False)

        if not isinstance(inline, bool):
            raise ValueError(
                "Field inline must be true or false."
            )

        fields.append({
            "name": name,
            "value": value,
            "inline": inline,
        })

    color = parse_color(data.get("color"))

    if color is None:
        raise ValueError("Invalid embed color.")

    cleaned = {
        "title": _text(
            data.get("title"),
            LIMITS["title"],
            "Title",
        ),
        "description": _text(
            data.get("description"),
            LIMITS["description"],
            "Description",
        ),
        "url": _url(
            data.get("url"),
            "Title URL",
        ),
        "color": color,
        "author": {
            "name": _text(
                author.get("name"),
                LIMITS["author"],
                "Author name",
            ),
            "url": _url(
                author.get("url"),
                "Author URL",
            ),
            "icon_url": _url(
                author.get("icon_url"),
                "Author icon URL",
            ),
        },
        "footer": {
            "text": _text(
                footer.get("text"),
                LIMITS["footer"],
                "Footer",
            ),
            "icon_url": (
                "server"
                if isinstance(footer.get("icon_url"), str)
                and footer.get("icon_url").strip().lower() == "server"
                else _url(
                    footer.get("icon_url"),
                    "Footer icon URL",
                )
            ),
        },
        "image_url": _url(
            image.get("url"),
            "Image URL",
        ),
        "thumbnail_url": (
            "server"
            if isinstance(thumbnail.get("url"), str)
            and thumbnail.get("url").strip().lower() == "server"
            else _url(
                thumbnail.get("url"),
                "Thumbnail URL",
            )
        ),
        "fields": fields,
        "timestamp": bool(data.get("timestamp")),
    }

    if not (
        cleaned["title"]
        or cleaned["description"]
        or cleaned["fields"]
    ):
        raise ValueError(
            "The embed needs a title, description, or at least one field."
        )

    _validate_total_length(cleaned)

    return cleaned


# =============================================================================
# PLACEHOLDERS
# =============================================================================

def _fill(text: str, guild: discord.Guild) -> str:
    """Replace dynamic placeholders when posting an embed."""

    if not text:
        return text

    return (
        text
        .replace("{server}", guild.name)
        .replace(
            "{count}",
            str(guild.member_count or 0),
        )
    )


# =============================================================================
# EMBED BUILDER
# =============================================================================

def embed_from_saved(
    data: dict,
    guild: discord.Guild,
) -> discord.Embed:

    footer = data.get("footer") or {}

    # Support older saved formats.
    if isinstance(footer, str):
        footer = {"text": footer}

    author = _as_dict(data.get("author"))

    embed = discord.Embed(
        title=_fill(data.get("title", ""), guild) or None,
        description=_fill(
            data.get("description", ""),
            guild,
        ) or None,
        url=data.get("url") or None,
        color=int(
            data.get("color", DEFAULT_COLOR)
        ),
    )

    if author.get("name"):
        embed.set_author(
            name=_fill(author["name"], guild),
            url=author.get("url") or None,
            icon_url=author.get("icon_url") or None,
        )

    for field in data.get("fields", []):
        embed.add_field(
            name=_fill(field["name"], guild),
            value=_fill(field["value"], guild),
            inline=field.get("inline", False),
        )

    if footer.get("text") or footer.get("icon_url"):
        footer_icon = footer.get("icon_url", "")

        if footer_icon.lower() == "server":
            footer_icon = (
                str(guild.icon.url)
                if guild.icon else ""
            )

        embed.set_footer(
            text=_fill(
                footer.get("text", ""),
                guild,
            ) or "\u200b",
            icon_url=footer_icon or None,
        )

    if data.get("thumbnail_url"):
        thumbnail_url = data["thumbnail_url"]

        if thumbnail_url.lower() == "server":
            thumbnail_url = (
                str(guild.icon.url)
                if guild.icon else ""
            )

        if thumbnail_url:
            embed.set_thumbnail(
                url=thumbnail_url
            )

    if data.get("image_url"):
        embed.set_image(
            url=data["image_url"]
        )

    if data.get("timestamp"):
        embed.timestamp = discord.utils.utcnow()

    return embed


# =============================================================================
# MANUAL EMBED CREATION MODAL
# =============================================================================

class EmbedForm(discord.ui.Modal, title="Create an Embed"):

    embed_title = discord.ui.TextInput(
        label="Embed Title",
        required=False,
        max_length=256,
        placeholder="Enter your embed title...",
    )

    description = discord.ui.TextInput(
        label="Description",
        style=discord.TextStyle.paragraph,
        required=False,
        max_length=4000,
        placeholder="Enter your embed description...",
    )

    color = discord.ui.TextInput(
        label="Embed Color",
        required=False,
        max_length=9,
        placeholder="Example: #ff69b4",
    )

    author_settings = discord.ui.TextInput(
        label="Author & Links",
        style=discord.TextStyle.paragraph,
        required=False,
        max_length=1000,
        placeholder=(
            "Name:\n"
            "Icon URL:\n"
            "Author URL:\n"
            "Title URL:"
        ),
    )

    appearance_settings = discord.ui.TextInput(
        label="Images, Footer & Fields",
        style=discord.TextStyle.paragraph,
        required=False,
        max_length=4000,
        placeholder=(
            "Thumbnail:\n"
            "Image:\n"
            "Footer:\n"
            "Footer Icon:\n"
            "Timestamp: yes\n"
            "Field: name | value | inline"
        ),
    )

    async def on_submit(
        self,
        interaction: discord.Interaction,
    ) -> None:

        guild = interaction.guild

        if guild is None:
            await interaction.response.send_message(
                "This modal can only be used inside a server.",
                ephemeral=True,
            )
            return

        try:
            title = self.embed_title.value.strip()
            description = self.description.value.strip()

            if len(title) > LIMITS["title"]:
                raise ValueError("Title is too long.")

            if len(description) > LIMITS["description"]:
                raise ValueError("Description is too long.")

            color = parse_color(
                self.color.value.strip()
            )

            if color is None:
                raise ValueError(
                    "Invalid color. Use a six-character HEX color."
                )

            # Author settings
            author, _ = _parse_modal_settings(
                self.author_settings.value,
                {
                    "name",
                    "icon url",
                    "author url",
                    "title url",
                },
            )

            author_name = author.get("name", "")
            author_icon = author.get("icon url", "")
            author_url = author.get("author url", "")
            title_url = author.get("title url", "")

            if author_name.lower() == "server":
                author_name = guild.name

            if author_icon.lower() == "server":
                author_icon = (
                    str(guild.icon.url)
                    if guild.icon else ""
                )

            author_icon = _url(
                author_icon,
                "Author icon URL",
            )

            author_url = _url(
                author_url,
                "Author URL",
            )

            title_url = _url(
                title_url,
                "Title URL",
            )

            if (
                author_icon or author_url
            ) and not author_name:
                raise ValueError(
                    "Author Name is required when using an author icon or URL."
                )

            if len(author_name) > LIMITS["author"]:
                raise ValueError("Author name is too long.")

            # Appearance settings
            appearance, repeated = _parse_modal_settings(
                self.appearance_settings.value,
                {
                    "thumbnail",
                    "image",
                    "footer",
                    "footer icon",
                    "timestamp",
                    "field",
                },
                repeatable={"field"},
            )

            # Thumbnail
            thumbnail = appearance.get("thumbnail", "")

            if thumbnail.lower() == "member":
                thumbnail = str(
                    interaction.user.display_avatar.url
                )

            thumbnail = _url(
                thumbnail,
                "Thumbnail URL",
            )

            # Main image
            image = appearance.get("image", "")

            if image.lower() == "banner":
                if not guild.banner:
                    raise ValueError(
                        "This server does not have a banner."
                    )

                image = str(guild.banner.url)

            image = _url(
                image,
                "Image URL",
            )

            # Footer
            footer_text = appearance.get("footer", "")
            footer_icon = appearance.get("footer icon", "")

            if len(footer_text) > LIMITS["footer"]:
                raise ValueError("Footer text is too long.")

            if footer_icon.lower() == "server":
                footer_icon = (
                    str(guild.icon.url)
                    if guild.icon else ""
                )

            footer_icon = _url(
                footer_icon,
                "Footer icon URL",
            )

            # Timestamp
            timestamp_value = appearance.get(
                "timestamp",
                "",
            ).lower()

            if timestamp_value not in {
                "",
                "yes",
                "true",
                "on",
                "1",
                "no",
                "false",
                "off",
                "0",
            }:
                raise ValueError(
                    "Timestamp must be yes or no."
                )

            timestamp = timestamp_value in {
                "yes",
                "true",
                "on",
                "1",
            }

            # Custom fields
            fields = repeated.get("field", [])

            if len(fields) > MAX_FIELDS:
                raise ValueError(
                    f"Maximum {MAX_FIELDS} custom fields allowed."
                )

            cleaned_fields = []

            for item in fields:
                parts = [
                    part.strip()
                    for part in item.split("|", 2)
                ]

                if len(parts) < 2:
                    raise ValueError(
                        "Invalid field format. Use:\n"
                        "Field: name | value | true/false"
                    )

                field_name = parts[0]
                field_value = parts[1]

                inline_value = (
                    parts[2].lower()
                    if len(parts) == 3
                    else "false"
                )

                if not field_name or not field_value:
                    raise ValueError(
                        "Every field needs a name and value."
                    )

                if len(field_name) > LIMITS["field_name"]:
                    raise ValueError(
                        "A field name is too long."
                    )

                if len(field_value) > LIMITS["field_value"]:
                    raise ValueError(
                        "A field value is too long."
                    )

                if inline_value not in {
                    "true",
                    "false",
                    "yes",
                    "no",
                    "1",
                    "0",
                    "inline",
                    "block",
                }:
                    raise ValueError(
                        "Field inline must be true or false."
                    )

                inline = inline_value in {
                    "true",
                    "yes",
                    "1",
                    "inline",
                }

                cleaned_fields.append({
                    "name": field_name,
                    "value": field_value,
                    "inline": inline,
                })

            # Final saved data
            data = {
                "title": title,
                "description": description,
                "url": title_url,
                "color": color,
                "author": {
                    "name": author_name,
                    "url": author_url,
                    "icon_url": author_icon,
                },
                "footer": {
                    "text": footer_text,
                    "icon_url": footer_icon,
                },
                "image_url": image,
                "thumbnail_url": thumbnail,
                "fields": cleaned_fields,
                "timestamp": timestamp,
            }

            if not (
                data["title"]
                or data["description"]
                or data["fields"]
            ):
                raise ValueError(
                    "Add a title, description, or at least one field."
                )

            _validate_total_length(data)

        except ValueError as error:
            await interaction.response.send_message(
                str(error),
                ephemeral=True,
            )
            return

        try:
            key = interaction.client.saved_embeds.create(
                guild.id,
                data,
            )

        except Exception:
            log.exception(
                "Failed to save manually created embed."
            )

            await interaction.response.send_message(
                "Couldn't save your embed. Please try again.",
                ephemeral=True,
            )
            return

        await interaction.response.send_message(
            (
                "Your embed has been saved successfully!\n\n"
                f"**Generated Key:** `{key}`\n\n"
                f"Preview: `/embedpreview {key}`\n"
                f"Post: `/embedsend {key}`"
            ),
            ephemeral=True,
            allowed_mentions=NO_MENTIONS,
        )


# =============================================================================
# EMBED CREATION VIEW
# =============================================================================

class CreateEmbedView(discord.ui.View):

    def __init__(self, author_id: int):
        super().__init__(timeout=120)
        self.author_id = author_id

    async def interaction_check(
        self,
        interaction: discord.Interaction,
    ) -> bool:

        if interaction.user.id != self.author_id:
            await interaction.response.send_message(
                "Only the person who ran this command can use these buttons.",
                ephemeral=True,
            )
            return False

        return True

    @discord.ui.button(
        label="Create Manually",
        style=discord.ButtonStyle.primary,
        emoji="📝",
    )
    async def manual_create(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ) -> None:

        await interaction.response.send_modal(
            EmbedForm()
        )


# =============================================================================
# EMBEDS COG
# =============================================================================

class Embeds(commands.Cog):

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    # -------------------------------------------------------------------------
    # SAVING JSON ATTACHMENTS
    # -------------------------------------------------------------------------

    async def _import_attachment(
        self,
        attachment: discord.Attachment,
    ) -> dict:

        if not attachment.filename.lower().endswith(".json"):
            raise ValueError(
                "Please upload a valid `.json` file."
            )

        if attachment.size > MAX_JSON_LENGTH:
            raise ValueError(
                f"JSON file cannot exceed {MAX_JSON_LENGTH} bytes."
            )

        try:
            raw = await attachment.read()
            raw = raw.decode("utf-8-sig")

        except (UnicodeDecodeError, discord.HTTPException) as error:
            raise ValueError(
                "Couldn't read the uploaded JSON file."
            ) from error

        return clean_embed_json(raw)

    # -------------------------------------------------------------------------
    # POST SAVED EMBED
    # -------------------------------------------------------------------------

    async def _post_saved(
        self,
        guild: discord.Guild,
        channel: discord.TextChannel,
        key: str,
    ) -> str:

        data = self.bot.saved_embeds.get(
            guild.id,
            key,
        )

        if data is None:
            return (
                f"There's no saved embed called `{key}`. "
                "Use `/embedlist` to see saved embeds."
            )

        try:
            embed = embed_from_saved(
                data,
                guild,
            )

            await channel.send(
                embed=embed,
                allowed_mentions=NO_MENTIONS,
            )

        except discord.Forbidden:
            return (
                f"I can't send messages in {channel.mention}. "
                "Check my permissions there."
            )

        except discord.HTTPException as error:
            log.warning(
                "Saved embed %s failed: %s",
                key,
                error,
            )

            return "Discord rejected that saved embed."

        return f"Successfully posted `{key}` in {channel.mention}."

    # =========================================================================
    # /embed
    # =========================================================================

    @app_commands.command(
        name="embed",
        description="Create and save an embed manually or using a JSON file",
    )
    @app_commands.describe(
        json_file="Optional Discord embed JSON file",
    )
    @app_commands.guild_only()
    @app_commands.default_permissions(
        manage_messages=True
    )
    @app_commands.checks.has_permissions(
        manage_messages=True
    )
    async def embed(
        self,
        interaction: discord.Interaction,
        json_file: discord.Attachment | None = None,
    ) -> None:

        guild = interaction.guild

        if guild is None:
            await interaction.response.send_message(
                "This command can only be used inside a server.",
                ephemeral=True,
            )
            return

        if not interaction.permissions.manage_messages:
            await interaction.response.send_message(
                "You need Manage Messages for this.",
                ephemeral=True,
            )
            return

        # JSON attachment mode
        if json_file is not None:
            await interaction.response.defer(
                ephemeral=True
            )

            try:
                data = await self._import_attachment(
                    json_file
                )

                key = self.bot.saved_embeds.create(
                    guild.id,
                    data,
                )

            except ValueError as error:
                await interaction.followup.send(
                    f"Invalid embed JSON: {error}",
                    ephemeral=True,
                )
                return

            except Exception:
                log.exception(
                    "Failed to import embed JSON attachment."
                )

                await interaction.followup.send(
                    "Couldn't save your embed. Please try again.",
                    ephemeral=True,
                )
                return

            await interaction.followup.send(
                (
                    "Your JSON embed has been saved successfully!\n\n"
                    f"**Generated Key:** `{key}`\n\n"
                    f"Preview: `/embedpreview {key}`\n"
                    f"Post: `/embedsend {key}`"
                ),
                ephemeral=True,
                allowed_mentions=NO_MENTIONS,
            )
            return

        # Manual creation mode
        view = CreateEmbedView(
            author_id=interaction.user.id,
        )

        menu_embed = discord.Embed(
            title="Create an Embed",
            description=(
                "Choose how you'd like to create your embed.\n\n"
                "📝 **Create Manually**\n"
                "Open an interactive form and customize your embed.\n\n"
                "📄 **Upload JSON**\n"
                "Run `/embed` again and attach your Discord embed JSON file.\n\n"
                "Your embed will automatically receive a unique key."
            ),
            color=DEFAULT_COLOR,
        )

        await interaction.response.send_message(
            embed=menu_embed,
            view=view,
            ephemeral=True,
            allowed_mentions=NO_MENTIONS,
        )

    # =========================================================================
    # /embedpreview
    # =========================================================================

    @app_commands.command(
        name="embedpreview",
        description="Preview a saved embed privately",
    )
    @app_commands.describe(
        key="The saved embed's key",
    )
    @app_commands.guild_only()
    @app_commands.default_permissions(
        manage_messages=True
    )
    @app_commands.checks.has_permissions(
        manage_messages=True
    )
    async def embedpreview(
        self,
        interaction: discord.Interaction,
        key: str,
    ) -> None:

        if not interaction.permissions.manage_messages:
            await interaction.response.send_message(
                "You need Manage Messages for this.",
                ephemeral=True,
            )
            return

        normalized = normalize_key(key)

        if normalized is None:
            await interaction.response.send_message(
                "Invalid embed key.",
                ephemeral=True,
            )
            return

        data = self.bot.saved_embeds.get(
            interaction.guild.id,
            normalized,
        )

        if data is None:
            await interaction.response.send_message(
                "No saved embed has that key.",
                ephemeral=True,
            )
            return

        try:
            embed = embed_from_saved(
                data,
                interaction.guild,
            )

        except (ValueError, TypeError, KeyError) as error:
            log.warning(
                "Could not preview embed %s: %s",
                normalized,
                error,
            )

            await interaction.response.send_message(
                "This saved embed contains invalid data.",
                ephemeral=True,
            )
            return

        await interaction.response.send_message(
            embed=embed,
            ephemeral=True,
            allowed_mentions=NO_MENTIONS,
        )

    # =========================================================================
    # /embedsend
    # =========================================================================

    @app_commands.command(
        name="embedsend",
        description="Post a saved embed in a channel",
    )
    @app_commands.describe(
        key="The saved embed's key",
        channel="Where to post it (default: current channel)",
    )
    @app_commands.guild_only()
    @app_commands.default_permissions(
        manage_messages=True
    )
    @app_commands.checks.has_permissions(
        manage_messages=True
    )
    async def embedsend(
        self,
        interaction: discord.Interaction,
        key: str,
        channel: discord.TextChannel | None = None,
    ) -> None:

        if not interaction.permissions.manage_messages:
            await interaction.response.send_message(
                "You need Manage Messages for this.",
                ephemeral=True,
            )
            return

        normalized = normalize_key(key)

        if normalized is None:
            await interaction.response.send_message(
                "Invalid embed key.",
                ephemeral=True,
            )
            return

        target = channel or interaction.channel

        if not isinstance(target, discord.TextChannel):
            await interaction.response.send_message(
                "Please select a valid text channel.",
                ephemeral=True,
            )
            return

        await interaction.response.defer(
            ephemeral=True
        )

        result = await self._post_saved(
            interaction.guild,
            target,
            normalized,
        )

        await interaction.followup.send(
            result,
            ephemeral=True,
            allowed_mentions=NO_MENTIONS,
        )

    # =========================================================================
    # /embedlist
    # =========================================================================

    @app_commands.command(
        name="embedlist",
        description="List all saved embeds in this server",
    )
    @app_commands.guild_only()
    @app_commands.default_permissions(
        manage_messages=True
    )
    @app_commands.checks.has_permissions(
        manage_messages=True
    )
    async def embedlist(
        self,
        interaction: discord.Interaction,
    ) -> None:

        if not interaction.permissions.manage_messages:
            await interaction.response.send_message(
                "You need Manage Messages for this.",
                ephemeral=True,
            )
            return

        keys = self.bot.saved_embeds.list_keys(
            interaction.guild.id
        )

        if not keys:
            content = (
                "No saved embeds yet. "
                "Use `/embed` to create one."
            )

        else:
            lines = [
                f"• `{key}`"
                for key in keys
            ]

            content = (
                f"**Saved Embeds ({len(keys)})**\n\n"
                + "\n".join(lines)
            )

        await interaction.response.send_message(
            content[:1900],
            ephemeral=True,
            allowed_mentions=NO_MENTIONS,
        )

    # =========================================================================
    # /embeddelete
    # =========================================================================

    @app_commands.command(
        name="embeddelete",
        description="Delete a saved embed",
    )
    @app_commands.describe(
        key="The saved embed's key",
    )
    @app_commands.guild_only()
    @app_commands.default_permissions(
        manage_messages=True
    )
    @app_commands.checks.has_permissions(
        manage_messages=True
    )
    async def embeddelete(
        self,
        interaction: discord.Interaction,
        key: str,
    ) -> None:

        if not interaction.permissions.manage_messages:
            await interaction.response.send_message(
                "You need Manage Messages for this.",
                ephemeral=True,
            )
            return

        normalized = normalize_key(key)

        if normalized is None:
            await interaction.response.send_message(
                "Invalid embed key.",
                ephemeral=True,
            )
            return

        removed = self.bot.saved_embeds.delete(
            interaction.guild.id,
            normalized,
        )

        if removed:
            content = (
                f"Successfully deleted `{normalized}`."
            )
        else:
            content = (
                "No saved embed has that key."
            )

        await interaction.response.send_message(
            content,
            ephemeral=True,
            allowed_mentions=NO_MENTIONS,
        )


# =============================================================================
# COG SETUP
# =============================================================================

async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(
        Embeds(bot)
    )
