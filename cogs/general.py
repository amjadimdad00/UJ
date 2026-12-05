import logging

import discord
from discord import app_commands
from discord.ext import commands

from configs.personality import AGE, LOCATION, NAME, is_special_user

log = logging.getLogger("bot.general")


class General(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    def _is_special_user(self, interaction: discord.Interaction) -> bool:
        return is_special_user(interaction.user.id)

    @app_commands.command(name="ping", description="Check if the bot is alive")
    async def ping(self, interaction: discord.Interaction) -> None:
        latency = round(self.bot.latency * 1000)
        await self.bot.ai_responses.respond(
            interaction,
            "The user ran /ping. Acknowledge that the bot is online without stating a latency.",
            "I'm online and ready.",
            facts=f"Latency: {latency} ms",
            special_user=self._is_special_user(interaction),
        )

    @app_commands.command(name="about", description="Learn about UJ")
    async def about(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        description = await self.bot.ai_responses.generate_response(
            "The user asked /about. Introduce yourself using the configured persona, "
            "your general vibe, and what you enjoy doing. Keep it brief and age-appropriate.",
            f"I'm {NAME}, {AGE}, from {LOCATION}. I'm chill, friendly, and here to chat.",
            special_user=self._is_special_user(interaction),
            user_id=interaction.user.id,
        )
        embed = discord.Embed(
            title=f"About {NAME}",
            description=description,
            color=0xff69b4,
        )
        await interaction.followup.send(
            embed=embed,
            ephemeral=True,
            allowed_mentions=discord.AllowedMentions.none(),
        )

    @app_commands.command(name="forgetme", description="Make UJ forget what she remembers about you")
    async def forgetme(self, interaction: discord.Interaction) -> None:
        memory = getattr(self.bot, "memory", None)
        removed = memory.forget(interaction.user.id) if memory is not None else False
        await interaction.response.send_message(
            "Done, I've forgotten our past chats." if removed else "I wasn't remembering anything about you.",
            ephemeral=True,
        )

    async def cog_app_command_error(
        self,
        interaction: discord.Interaction,
        error: app_commands.AppCommandError,
    ) -> None:
        self.bot.log_error(error)
        await self.bot.ai_responses.respond(
            interaction,
            "A general slash command could not be completed. Explain that briefly without "
            "claiming it succeeded or exposing internal error details.",
            "That command couldn't be completed just now. Please try again.",
            ephemeral=True,
            special_user=is_special_user(interaction.user.id),
        )


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(General(bot))
