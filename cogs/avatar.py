"""Avatar command cog - displays user avatars with format selection buttons."""

import logging
from enum import Enum
from typing import Optional, Union

import discord
from discord import app_commands
from discord.ext import commands

from configs.personality import is_special_user

log = logging.getLogger("bot.avatar")


class AvatarFormat(Enum):
    """Supported avatar image formats."""
    PNG = "png"
    JPG = "jpg"
    WEBP = "webp"


class AvatarView(discord.ui.View):
    """Avatar format selection buttons."""

    def __init__(
        self,
        member: Union[discord.Member, discord.User],
        author_id: int,
        timeout: float = 300.0,
    ) -> None:
        super().__init__(timeout=timeout)
        self.member = member
        self.author_id = author_id
        self.message: Optional[discord.Message] = None

    @discord.ui.button(label="PNG", style=discord.ButtonStyle.primary)
    async def png_button(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ) -> None:
        await self._handle_format_selection(interaction, AvatarFormat.PNG)

    @discord.ui.button(label="JPG", style=discord.ButtonStyle.primary)
    async def jpg_button(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ) -> None:
        await self._handle_format_selection(interaction, AvatarFormat.JPG)

    @discord.ui.button(label="WEBP", style=discord.ButtonStyle.primary)
    async def webp_button(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ) -> None:
        await self._handle_format_selection(interaction, AvatarFormat.WEBP)

    async def _handle_format_selection(
        self,
        interaction: discord.Interaction,
        format_: AvatarFormat,
    ) -> None:
        """Handle avatar format selection."""

        if interaction.user.id != self.author_id:
            await interaction.response.send_message(
                "You can't select a format for someone else's avatar command.",
                ephemeral=True,
            )
            return

        try:
            avatar_url = self._get_avatar_url(format_)

            if avatar_url is None:
                await interaction.response.send_message(
                    f"Avatar unavailable in {format_.value.upper()} format.",
                    ephemeral=True,
                )
                return

            await interaction.response.send_message(
                f"**{format_.value.upper()} Avatar URL:**\n{avatar_url}",
                ephemeral=True,
            )

        except Exception:
            log.exception(
                "Error generating avatar URL for %s",
                format_.value,
            )

            await interaction.response.send_message(
                "Could not generate the avatar URL. Please try again.",
                ephemeral=True,
            )

    def _get_avatar_url(
        self,
        format_: AvatarFormat,
    ) -> Optional[str]:
        """Generate the requested avatar URL."""

        avatar = self.member.display_avatar

        try:
            # Convert animated avatars to a static image for these formats.
            asset = avatar.with_static_format(format_.value)
            return str(asset.url)

        except (ValueError, TypeError):
            return None

    async def on_timeout(self) -> None:
        """Disable buttons when the view expires."""

        for child in self.children:
            if isinstance(child, discord.ui.Button):
                child.disabled = True

        if self.message is not None:
            try:
                await self.message.edit(view=self)
            except discord.HTTPException:
                pass


class AvatarCog(commands.Cog):
    """Avatar command cog."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    def _build_avatar_embed(
        self,
        member: Union[discord.Member, discord.User],
        requested_by: Union[discord.Member, discord.User],
    ) -> discord.Embed:
        """Build the common avatar embed."""

        embed = discord.Embed(
            title=f"Avatar of {member.display_name}",
            color=0xff69b4,
        )

        embed.add_field(
            name="Display Name",
            value=member.display_name,
            inline=True,
        )

        embed.add_field(
            name="Username",
            value=str(member),
            inline=True,
        )

        embed.set_image(url=member.display_avatar.url)

        embed.set_footer(
            text=f"Requested by {requested_by.display_name}"
        )

        return embed

    async def _handle_avatar(
        self,
        interaction: discord.Interaction,
        member: Optional[discord.User] = None,
    ) -> None:
        """Shared avatar handler for prefix and slash commands."""

        target_member = member or interaction.user

        embed = self._build_avatar_embed(
            target_member,
            interaction.user,
        )

        view = AvatarView(
            member=target_member,
            author_id=interaction.user.id,
        )

        try:
            await interaction.response.send_message(
                embed=embed,
                view=view,
                allowed_mentions=discord.AllowedMentions.none(),
            )

            # Store the original message for timeout handling.
            view.message = await interaction.original_response()

        except discord.Forbidden:
            if not interaction.response.is_done():
                await interaction.response.send_message(
                    "I don't have permission to send embeds in this channel.",
                    ephemeral=True,
                )
            else:
                await interaction.followup.send(
                    "I don't have permission to send embeds in this channel.",
                    ephemeral=True,
                )

        except Exception:
            log.exception(
                "Error displaying avatar for user %s",
                target_member.id,
            )

            if not interaction.response.is_done():
                await self._handle_error(
                    interaction,
                    "Could not display the avatar.",
                )
            else:
                await interaction.followup.send(
                    "Could not display the avatar. Please try again.",
                    ephemeral=True,
                )

    @app_commands.command(
        name="avatar",
        description="View a member's avatar",
    )
    @app_commands.describe(
        member="The member whose avatar you want to view (defaults to yourself)"
    )
    async def avatar(
        self,
        interaction: discord.Interaction,
        member: Optional[discord.User] = None,
    ) -> None:
        """Slash avatar command."""

        await self._handle_avatar(interaction, member)

    async def _handle_error(
        self,
        interaction: discord.Interaction,
        message: str,
    ) -> None:
        """Handle avatar errors."""

        await self.bot.ai_responses.respond(
            interaction,
            f"An avatar command error occurred. {message}",
            message,
            ephemeral=True,
            special_user=is_special_user(interaction.user.id),
        )

    async def cog_app_command_error(
        self,
        interaction: discord.Interaction,
        error: app_commands.AppCommandError,
    ) -> None:
        """Handle slash and dispatched prefix command errors."""

        self.bot.log_error(error)

        if isinstance(error, app_commands.CommandInvokeError):
            original = error.original

            if isinstance(original, discord.NotFound):
                await self._handle_error(
                    interaction,
                    "Member not found or does not exist.",
                )
                return

            if isinstance(original, discord.Forbidden):
                await self._handle_error(
                    interaction,
                    "I don't have permission to access that member.",
                )
                return

        await self.bot.ai_responses.respond(
            interaction,
            "The avatar command could not be completed.",
            "That avatar command couldn't be completed. Please try again.",
            ephemeral=True,
            special_user=is_special_user(interaction.user.id),
        )


async def setup(bot: commands.Bot) -> None:
    """Load the avatar cog."""

    await bot.add_cog(AvatarCog(bot))
