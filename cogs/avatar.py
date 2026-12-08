"""Avatar command cog - displays user avatars with format selection."""

import logging
from enum import Enum
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

from configs.personality import NAME, is_special_user

log = logging.getLogger("bot.avatar")


class AvatarFormat(Enum):
    """Supported avatar image formats."""
    PNG = "png"
    JPG = "jpg"
    WEBP = "webp"


class AvatarView(discord.ui.View):
    """View for avatar format selection buttons."""

    def __init__(
        self,
        member: discord.Member,
        timeout: float = 300.0,
    ) -> None:
        super().__init__(timeout=timeout)
        self.member = member
        self.author_id = None  # Will be set when interaction starts

    @discord.ui.button(label="PNG", style=discord.ButtonStyle.primary)
    async def png_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        await self._handle_format_selection(interaction, AvatarFormat.PNG)

    @discord.ui.button(label="JPG", style=discord.ButtonStyle.primary)
    async def jpg_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        await self._handle_format_selection(interaction, AvatarFormat.JPG)

    @discord.ui.button(label="WEBP", style=discord.ButtonStyle.primary)
    async def webp_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        await self._handle_format_selection(interaction, AvatarFormat.WEBP)

    async def _handle_format_selection(
        self, interaction: discord.Interaction, format_: AvatarFormat
    ) -> None:
        """Handle format button clicks and send the avatar URL."""
        # Check if the user is the one who initiated the command
        if self.author_id is not None and interaction.user.id != self.author_id:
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
        except Exception as error:
            log.error("Error generating avatar URL for %s: %s", format_, error)
            await interaction.response.send_message(
                "Could not generate the avatar URL. Please try again.",
                ephemeral=True,
            )

    def _get_avatar_url(self, format_: AvatarFormat) -> Optional[str]:
        """Get the avatar URL in the specified format."""
        # Use the member's avatar if available, otherwise use their default avatar
        avatar = self.member.avatar or self.member.default_avatar

        if avatar is None:
            return None

        # Discord avatar URLs support format conversion via query parameters
        # For animated avatars, we need to handle .gif format
        base_url = avatar.with_format(format_.value)

        # Check if the format is supported
        if format_.value == "jpg":
            # JPG doesn't support transparency, but Discord will handle this
            pass
        elif format_.value == "webp":
            # WebP is fully supported
            pass
        elif format_.value == "png":
            # PNG is the default and fully supported
            pass

        return str(base_url)

    async def on_timeout(self) -> None:
        """Disable buttons when the view times out."""
        for child in self.children:
            if isinstance(child, discord.ui.Button):
                child.disabled = True
        # Note: We cannot edit the original message on timeout without storing the message


class AvatarCog(commands.Cog):
    """Avatar command cog."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @app_commands.command(name="avatar", description="View a member's avatar")
    @app_commands.describe(
        member="The member whose avatar you want to view (defaults to yourself)"
    )
    async def avatar(
        self,
        interaction: discord.Interaction,
        member: Optional[discord.Member] = None,
    ) -> None:
        """Display a member's avatar with format selection buttons."""
        # Resolve the member - use the command invoker if none specified
        target_member = member if member is not None else interaction.user

        # Ensure we have a Member object (not just User)
        if not isinstance(target_member, discord.Member):
            # This shouldn't happen in a guild context, but handle it gracefully
            await interaction.response.send_message(
                "Member information could not be retrieved.",
                ephemeral=True,
            )
            return

        # Create the embed
        embed = self._build_avatar_embed(target_member, interaction)

        # Create the view with buttons
        view = AvatarView(target_member)

        # Store the author ID for interaction checking
        view.author_id = interaction.user.id

        # Send the response
        try:
            await interaction.response.send_message(
                embed=embed,
                view=view,
                allowed_mentions=discord.AllowedMentions.none(),
            )
        except discord.Forbidden:
            await interaction.response.send_message(
                "I don't have permission to send embeds in this channel.",
                ephemeral=True,
            )
        except Exception as error:
            log.error("Error sending avatar command for %s", target_member.id, exc_info=error)
            await self._handle_error(interaction, "Could not display the avatar.")

    def _build_avatar_embed(self, member: discord.Member, interaction: discord.Interaction) -> discord.Embed:
        """Build the avatar display embed."""
        embed = discord.Embed(
            title=f"Avatar of {member.display_name}",
            color=0xff69b4,  # Soft pink color matching UJ's theme
        )

        # Add member info
        embed.add_field(name="Display Name", value=member.display_name, inline=True)
        embed.add_field(name="Username", value=str(member), inline=True)

        # Add avatar preview using the highest resolution
        avatar_url = member.display_avatar.url
        embed.set_image(url=avatar_url)

        # Add footer with timestamp
        embed.set_footer(text=f"Requested by {interaction.user.display_name}")

        return embed

    async def _handle_error(
        self, interaction: discord.Interaction, message: str
    ) -> None:
        """Send an error message using the AI response service."""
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
        """Handle errors for avatar slash commands."""
        self.bot.log_error(error)

        # Check for specific error types
        if isinstance(error, app_commands.CommandInvokeError):
            original = error.original
            if isinstance(original, discord.NotFound):
                await self._handle_error(
                    interaction, "Member not found or does not exist."
                )
                return
            if isinstance(original, discord.Forbidden):
                await self._handle_error(
                    interaction, "I don't have permission to access that member."
                )
                return

        # Generic error handling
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
