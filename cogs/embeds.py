"""Embeds.

/embed                       quick form: title, description, color, image, footer
/embedimport key embed_json  save an embed from JSON (the same JSON format Discord bots use)
/embedpreview key            show a saved embed to you only
/embedsend key [channel]     post a saved embed anywhere
/embedlist                   list saved keys
/embeddelete key             delete a saved embed

Prefix versions: ?embedimport, ?embedpreview, ?embedsend, ?embedlist, ?embeddelete.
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

DEFAULT_COLOR = 0xFF69B4  # the same pink UJ uses elsewhere
NO_MENTIONS = discord.AllowedMentions.none()
MAX_JSON_LENGTH = 6000
MAX_FIELDS = 25
LIMITS = {
    "title": 256,
    "description": 4096,
    "field_name": 256,
    "field_value": 1024,
    "footer": 2048,
    "author": 256,
}


# ----- validation ----------------------------------------------------------------------


def parse_color(value) -> int | None:
    """Accept a Discord color number, or hex text like '#ffb6c1'. Empty means the default pink."""
    if value is None or value == "":
        return DEFAULT_COLOR
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if 0 <= value <= 0xFFFFFF else None
    if isinstance(value, str):
        cleaned = value.strip().lower().removeprefix("#").removeprefix("0x")
        if len(cleaned) == 6 and all(ch in "0123456789abcdef" for ch in cleaned):
            return int(cleaned, 16)
    return None


def is_web_url(text) -> bool:
    if not isinstance(text, str):
        return False
    parsed = urlparse(text)
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


def _as_dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def _text(value, limit: int, label: str) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError(f"{label} must be text.")
    if len(value) > limit:
        raise ValueError(f"{label} is longer than {limit} characters.")
    return value.strip()


def _url(value, label: str) -> str:
    if value in (None, ""):
        return ""
    if not is_web_url(value):
        raise ValueError(f"{label} must be a full http or https link.")
    return value

def _parse_modal_settings(raw: str, allowed_keys: set[str], repeatable: set[str] = frozenset()):
    options = {}
    repeated = {}

    for line_number, line in enumerate(raw.splitlines(), start=1):
        line = line.strip()

        if not line:
            continue

        if ":" not in line:
            raise ValueError(
                f"Invalid setting on line {line_number}. Use `Setting: value`."
            )

        key, value = line.split(":", 1)
        key = key.strip().lower().replace("_", " ").replace("-", " ")
        value = value.strip()

        if key not in allowed_keys:
            raise ValueError(f"Unknown setting: `{key}`.")

        if key in repeatable:
            repeated.setdefault(key, []).append(value)
        else:
            if key in options:
                raise ValueError(f"Specify `{key}` only once.")
            options[key] = value

    return options, repeated

def clean_embed_json(raw: str) -> dict:
    """Check pasted embed JSON and return a clean saved embed. Raises ValueError with a reason."""
    if len(raw) > MAX_JSON_LENGTH:
        raise ValueError(f"The JSON is longer than {MAX_JSON_LENGTH} characters.")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as error:
        raise ValueError(f"That isn't valid JSON ({error.msg}).") from error
    if not isinstance(data, dict):
        raise ValueError("The JSON must be a single embed object that starts with `{`.")

    author = _as_dict(data.get("author"))
    footer = _as_dict(data.get("footer"))
    image = _as_dict(data.get("image"))
    thumbnail = _as_dict(data.get("thumbnail"))

    raw_fields = data.get("fields") or []
    if not isinstance(raw_fields, list) or len(raw_fields) > MAX_FIELDS:
        raise ValueError(f"Use up to {MAX_FIELDS} fields.")
    fields = []
    for item in raw_fields:
        item = _as_dict(item)
        name = _text(item.get("name"), LIMITS["field_name"], "A field name")
        value = _text(item.get("value"), LIMITS["field_value"], "A field value")
        if not name or not value:
            raise ValueError("Every field needs both a name and a value.")
        fields.append({"name": name, "value": value, "inline": bool(item.get("inline", False))})

    color = parse_color(data.get("color"))
    if color is None:
        raise ValueError("That color isn't valid.")

    cleaned = {
        "title": _text(data.get("title"), LIMITS["title"], "The title"),
        "description": _text(data.get("description"), LIMITS["description"], "The description"),
        "url": _url(data.get("url"), "The title link"),
        "color": color,
        "author": {
            "name": _text(author.get("name"), LIMITS["author"], "The author name"),
            "url": _url(author.get("url"), "The author link"),
            "icon_url": _url(author.get("icon_url"), "The author icon"),
        },
        "footer": {
            "text": _text(footer.get("text"), LIMITS["footer"], "The footer text"),
            "icon_url": _url(footer.get("icon_url"), "The footer icon"),
        },
        "image_url": _url(image.get("url"), "The image"),
        "thumbnail_url": _url(thumbnail.get("url"), "The thumbnail"),
        "fields": fields,
    }
    if not (cleaned["title"] or cleaned["description"] or fields):
        raise ValueError("The embed needs a title, a description, or at least one field.")
    return cleaned


# ----- building -------------------------------------------------------------------------


def _fill(text: str, guild: discord.Guild) -> str:
    if not text:
        return text
    return text.replace("{server}", guild.name).replace("{count}", str(guild.member_count or 0))


def embed_from_saved(data: dict, guild: discord.Guild) -> discord.Embed:
    """Build a discord.Embed from a saved embed. Also reads the older simple format."""
    embed = discord.Embed(
        title=_fill(data.get("title", ""), guild) or None,
        description=_fill(data.get("description", ""), guild) or None,
        url=data.get("url") or None,
        color=int(data.get("color", DEFAULT_COLOR)),
    )

    author = _as_dict(data.get("author"))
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

    footer = data.get("footer") or {}
    if isinstance(footer, str):  # older saved format
        footer = {"text": footer}
    if footer.get("text") or footer.get("icon_url"):
        embed.set_footer(text=_fill(footer.get("text", ""), guild) or "\u200b", icon_url=footer.get("icon_url") or None)

    if data.get("thumbnail_url"):
        embed.set_thumbnail(url=data["thumbnail_url"])
    if data.get("image_url"):
        embed.set_image(url=data["image_url"])
    return embed


# ----- quick form -----------------------------------------------------------------------

class EmbedForm(discord.ui.Modal, title="Create an embed"):

    # 1. Main content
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

    # 2. Color
    color = discord.ui.TextInput(
        label="Embed Color",
        required=False,
        max_length=9,
        placeholder="Example: #ff69b4",
    )

    # 3. Author and links
    author_settings = discord.ui.TextInput(
        label="Author & Links",
        style=discord.TextStyle.paragraph,
        required=False,
        max_length=1000,
        placeholder="Name:\nIcon URL:\nAuthor URL:\nTitle URL:",
    )

    # 4. Media, footer, timestamp and custom fields
    appearance_settings = discord.ui.TextInput(
        label="Images, Footer & Custom Fields",
        style=discord.TextStyle.paragraph,
        required=False,
        max_length=4000,
        placeholder=(
            "Thumbnail:\nImage:\nFooter:\nFooter Icon:\n"
            "Timestamp:\nField: name | value | inline"
        ),
    )

    def __init__(self, target: discord.TextChannel) -> None:
        super().__init__()
        self.target = target

    async def on_submit(self, interaction: discord.Interaction) -> None:
        guild = interaction.guild

        if guild is None:
            await interaction.response.send_message(
                "This modal can only be used inside a server.",
                ephemeral=True,
            )
            return

        try:
            # Main content
            title = self.embed_title.value.strip()
            description = self.description.value.strip()

            color = parse_color(self.color.value.strip())

            if color is None:
                raise ValueError(
                    "Invalid color. Use a six-character HEX color."
                )

            # Author and links
            author, _ = _parse_modal_settings(
                self.author_settings.value,
                {
                    "name",
                    "icon url",
                    "author url",
                    "title url",
                },
            )

            # Images, footer and fields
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

            # Title URL
            title_url = author.get("title url", "")

            if title_url and not is_web_url(title_url):
                raise ValueError("Title URL must be a valid HTTP or HTTPS link.")

            # Author
            author_name = author.get("name", "")
            author_icon = author.get("icon url", "")
            author_url = author.get("author url", "")

            if author_icon.lower() == "server":
                author_icon = guild.icon.url if guild.icon else ""

            elif author_icon:
                author_icon = _url(author_icon, "Author icon URL")

            if author_url:
                author_url = _url(author_url, "Author URL")

            if author_name.lower() == "server":
                author_name = guild.name

            if (author_icon or author_url) and not author_name:
                raise ValueError(
                    "Author Name is required when using an author icon or URL."
                )

            # Build embed
            embed = discord.Embed(
                title=_fill(title, guild) or None,
                description=_fill(description, guild) or None,
                url=title_url or None,
                color=color,
            )

            if author_name:
                embed.set_author(
                    name=_fill(author_name, guild),
                    icon_url=author_icon or None,
                    url=author_url or None,
                )

            # Thumbnail
            thumbnail = appearance.get("thumbnail", "")

            if thumbnail.lower() == "member":
                thumbnail = interaction.user.display_avatar.url

            elif thumbnail:
                thumbnail = _url(thumbnail, "Thumbnail URL")

            if thumbnail:
                embed.set_thumbnail(url=thumbnail)

            # Main image
            image = appearance.get("image", "")

            if image.lower() == "banner":
                if not guild.banner:
                    raise ValueError(
                        "This server does not have a banner."
                    )
                image = guild.banner.url

            elif image:
                image = _url(image, "Image URL")

            if image:
                embed.set_image(url=image)

            # Footer
            footer_text = appearance.get("footer", "")
            footer_icon = appearance.get("footer icon", "")

            if footer_icon.lower() == "server":
                footer_icon = guild.icon.url if guild.icon else ""

            elif footer_icon:
                footer_icon = _url(footer_icon, "Footer icon URL")

            if footer_text or footer_icon:
                embed.set_footer(
                    text=_fill(footer_text, guild) or "\u200b",
                    icon_url=footer_icon or None,
                )

            # Timestamp
            timestamp = appearance.get("timestamp", "").lower()

            if timestamp in {"yes", "true", "on", "1"}:
                embed.timestamp = discord.utils.utcnow()

            elif timestamp not in {"", "no", "false", "off", "0"}:
                raise ValueError(
                    "Timestamp must be yes or no."
                )

            # Custom fields
            fields = repeated.get("field", [])

            if len(fields) > MAX_FIELDS:
                raise ValueError(
                    f"You can add a maximum of {MAX_FIELDS} fields."
                )

            for item in fields:
                parts = [part.strip() for part in item.split("|", 2)]

                if len(parts) < 2:
                    raise ValueError(
                        "Invalid field format. Use: name | value | true/false"
                    )

                field_name = parts[0]
                field_value = parts[1]
                inline_value = parts[2].lower() if len(parts) == 3 else "false"

                if not field_name or not field_value:
                    raise ValueError(
                        "Every custom field needs a name and value."
                    )

                if len(field_name) > LIMITS["field_name"]:
                    raise ValueError("A field name is too long.")

                if len(field_value) > LIMITS["field_value"]:
                    raise ValueError("A field value is too long.")

                if inline_value not in {
                    "true", "false", "yes", "no",
                    "1", "0", "inline", "block",
                }:
                    raise ValueError(
                        "Field inline value must be true or false."
                    )

                inline = inline_value in {"true", "yes", "1", "inline"}

                embed.add_field(
                    name=_fill(field_name, guild),
                    value=_fill(field_value, guild),
                    inline=inline,
                )

            if not (embed.title or embed.description or embed.fields):
                raise ValueError(
                    "Add a title, description, or at least one custom field."
                )

            total_length = (
                len(embed.title or "")
                + len(embed.description or "")
                + len(embed.author.name or "")
                + len(embed.footer.text or "")
                + sum(
                    len(field.name) + len(field.value)
                    for field in embed.fields
                )
            )

            if total_length > 6000:
                raise ValueError(
                    "The total embed content exceeds Discord's 6000-character limit."
                )

        except ValueError as error:
            await interaction.response.send_message(
                str(error),
                ephemeral=True,
            )
            return

        try:
            await self.target.send(
                embed=embed,
                allowed_mentions=NO_MENTIONS,
            )

        except discord.Forbidden:
            await interaction.response.send_message(
                f"I can't send messages in {self.target.mention}. "
                "Check my permissions there.",
                ephemeral=True,
            )
            return

        except discord.HTTPException as error:
            log.warning("Embed creation failed: %s", error)
            await interaction.response.send_message(
                "Discord couldn't send this embed. Please check its contents.",
                ephemeral=True,
            )
            return

        await interaction.response.send_message(
            f"Embed successfully posted in {self.target.mention}.",
            ephemeral=True,
        )

class CreateEmbedView(discord.ui.View):
    def __init__(
        self,
        target: discord.TextChannel,
        author_id: int
    ) -> None:
        super().__init__(timeout=120)
        self.target = target
        self.author_id = author_id

    @discord.ui.button(
        label="Create Embed",
        style=discord.ButtonStyle.primary,
        emoji="📝"
    )
    async def create_embed(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button
    ) -> None:
        if interaction.user.id != self.author_id:
            await interaction.response.send_message(
                "Only the person who ran this command can use this button.",
                ephemeral=True
            )
            return

        await interaction.response.send_modal(
            EmbedForm(self.target)
        )


# ----- cog ------------------------------------------------------------------------------


class Embeds(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    async def _post_saved(self, guild: discord.Guild, channel, key: str) -> str:
        data = self.bot.saved_embeds.get(guild.id, key)
        if data is None:
            return f"There's no saved embed called `{key}`. Use `/embedlist` to see them."
        try:
            await channel.send(embed=embed_from_saved(data, guild), allowed_mentions=NO_MENTIONS)
        except discord.Forbidden:
            return f"I can't send messages in {channel.mention}. Check my permissions there."
        except discord.HTTPException as error:
            log.warning("Saved embed %s failed: %s", key, error)
            return "Discord rejected that saved embed."
        return f"Posted `{key}` in {channel.mention}."

    # ----- /embed (quick form) ---------------------------------------------------------

    @app_commands.command(name="embed", description="Create and post an embed using a quick form")
    @app_commands.describe(channel="Where to post it (default: this channel)")
    @app_commands.guild_only()
    @app_commands.default_permissions(manage_messages=True)
    @app_commands.checks.has_permissions(manage_messages=True)
    async def embed(
        self,
        interaction: discord.Interaction,
        channel: discord.TextChannel | None = None
    ) -> None:

        target = channel or interaction.channel

        if getattr(interaction, "is_prefix_command", False):
            if not interaction.permissions.manage_messages:
                await interaction.response.send_message(
                    "You need Manage Messages for this.",
                    ephemeral=True
                )
                return

            await interaction.response.send_message(
                f"Ready to create an embed in {target.mention}!",
                view=CreateEmbedView(target, interaction.user.id)
            )
            return

        await interaction.response.send_modal(
            EmbedForm(target)
        )

    # ----- saved embeds ----------------------------------------------------------------

    @app_commands.command(name="embedimport", description="Save an embed under a key, from embed JSON")
    @app_commands.describe(key="Short name, e.g. welcome (letters, numbers, - and _)", embed_json="The embed JSON")
    @app_commands.guild_only()
    @app_commands.default_permissions(manage_messages=True)
    @app_commands.checks.has_permissions(manage_messages=True)
    async def embedimport(self, interaction: discord.Interaction, key: str, embed_json: str) -> None:
        if not interaction.permissions.manage_messages:  # prefix calls skip the decorator above
            await interaction.response.send_message("You need Manage Messages for this.", ephemeral=True)
            return
        normalized = normalize_key(key or "")
        if normalized is None:
            await interaction.response.send_message(
                "Keys can only use letters, numbers, `-` and `_` (up to 32 characters).",
                ephemeral=True,
            )
            return
        try:
            data = clean_embed_json(embed_json or "")
        except ValueError as error:
            await interaction.response.send_message(str(error), ephemeral=True)
            return
        replaced = self.bot.saved_embeds.save(interaction.guild_id, normalized, data)
        note = " (replaced the old one)" if replaced else ""
        await interaction.response.send_message(
            f"Saved `{normalized}`{note}. Preview with `/embedpreview {normalized}`, post with `/embedsend {normalized}`.",
            ephemeral=True,
        )

    @app_commands.command(name="embedpreview", description="Preview a saved embed (only you see it)")
    @app_commands.describe(key="The saved embed's key")
    @app_commands.guild_only()
    @app_commands.default_permissions(manage_messages=True)
    @app_commands.checks.has_permissions(manage_messages=True)
    async def embedpreview(self, interaction: discord.Interaction, key: str) -> None:
        if not interaction.permissions.manage_messages:  # prefix calls skip the decorator above
            await interaction.response.send_message("You need Manage Messages for this.", ephemeral=True)
            return
        normalized = normalize_key(key) or key.strip().lower()
        data = self.bot.saved_embeds.get(interaction.guild_id, normalized)
        if data is None:
            await interaction.response.send_message("No saved embed has that key.", ephemeral=True)
            return
        await interaction.response.send_message(
            embed=embed_from_saved(data, interaction.guild),
            ephemeral=True,
            allowed_mentions=NO_MENTIONS,
        )

    @app_commands.command(name="embedsend", description="Post a saved embed by its key")
    @app_commands.describe(key="The saved embed's key", channel="Where to post it (default: this channel)")
    @app_commands.guild_only()
    @app_commands.default_permissions(manage_messages=True)
    @app_commands.checks.has_permissions(manage_messages=True)
    async def embedsend(self, interaction: discord.Interaction, key: str, channel: discord.TextChannel | None = None) -> None:
        if not interaction.permissions.manage_messages:  # prefix calls skip the decorator above
            await interaction.response.send_message("You need Manage Messages for this.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        normalized = normalize_key(key) or key.strip().lower()
        text = await self._post_saved(interaction.guild, channel or interaction.channel, normalized)
        await interaction.followup.send(text, ephemeral=True, allowed_mentions=NO_MENTIONS)

    @app_commands.command(name="embedlist", description="List saved embed keys in this server")
    @app_commands.guild_only()
    @app_commands.default_permissions(manage_messages=True)
    @app_commands.checks.has_permissions(manage_messages=True)
    async def embedlist(self, interaction: discord.Interaction) -> None:
        if not interaction.permissions.manage_messages:  # prefix calls skip the decorator above
            await interaction.response.send_message("You need Manage Messages for this.", ephemeral=True)
            return
        keys = self.bot.saved_embeds.list_keys(interaction.guild_id)
        text = ", ".join(f"`{key}`" for key in keys) if keys else "No saved embeds yet. Use `/embedimport`."
        await interaction.response.send_message(text[:1900], ephemeral=True, allowed_mentions=NO_MENTIONS)

    @app_commands.command(name="embeddelete", description="Delete a saved embed")
    @app_commands.describe(key="The saved embed's key")
    @app_commands.guild_only()
    @app_commands.default_permissions(manage_messages=True)
    @app_commands.checks.has_permissions(manage_messages=True)
    async def embeddelete(self, interaction: discord.Interaction, key: str) -> None:
        if not interaction.permissions.manage_messages:  # prefix calls skip the decorator above
            await interaction.response.send_message("You need Manage Messages for this.", ephemeral=True)
            return
        cleaned = key.strip().lower()
        removed = self.bot.saved_embeds.delete(interaction.guild_id, cleaned)
        text = f"Deleted `{cleaned}`." if removed else "No saved embed has that key."
        await interaction.response.send_message(text, ephemeral=True)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Embeds(bot))