"""Give or remove a role from a member.

/role give | remove   (prefix: ?role give @member @role / ?role remove @member @role)
"""

import logging

import discord
from discord import app_commands
from discord.ext import commands

log = logging.getLogger("bot.roles")

ROLE_ACTIONS = ("give", "remove")
NO_MENTIONS = discord.AllowedMentions.none()


def role_problem(guild: discord.Guild, actor: discord.Member, role: discord.Role) -> str | None:
    """Return why this role can't be changed, or None if it can."""
    if role.is_default() or role.managed:
        return "That role can't be given or removed by a bot."
    if role >= guild.me.top_role:
        return "That role is above my highest role. Move my role higher in Server Settings > Roles."
    if actor.id != guild.owner_id and role >= actor.top_role:
        return "That role is at or above your highest role, so you can't change it."
    return None


class Roles(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    async def _change(
        self,
        guild: discord.Guild,
        actor: discord.Member,
        member: discord.Member,
        role: discord.Role,
        give: bool,
    ) -> str:
        problem = role_problem(guild, actor, role)
        if problem:
            return problem
        try:
            if give:
                if role in member.roles:
                    return f"{member.mention} already has {role.mention}."
                await member.add_roles(role, reason=f"/role by {actor}")
                return f"Gave {role.mention} to {member.mention}."
            if role not in member.roles:
                return f"{member.mention} doesn't have {role.mention}."
            await member.remove_roles(role, reason=f"/role removed by {actor}")
            return f"Removed {role.mention} from {member.mention}."
        except discord.Forbidden:
            return "I don't have permission to change that member's roles."

    @app_commands.command(name="role", description="Give or remove a role from a member")
    @app_commands.describe(action="give or remove", member="The member", role="The role")
    @app_commands.choices(
        action=[
            app_commands.Choice(name="give", value="give"),
            app_commands.Choice(name="remove", value="remove"),
        ]
    )
    @app_commands.guild_only()
    @app_commands.default_permissions(manage_roles=True)
    @app_commands.checks.has_permissions(manage_roles=True)
    async def role(
        self,
        interaction: discord.Interaction,
        action: str,
        member: discord.Member,
        role: discord.Role,
    ) -> None:
        if not interaction.permissions.manage_roles:  # prefix calls skip the decorator above
            await interaction.response.send_message("You need Manage Roles for this.", ephemeral=True)
            return
        action = action.lower()
        if action not in ROLE_ACTIONS:
            await interaction.response.send_message("Use give or remove.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        text = await self._change(
            interaction.guild,
            interaction.user,
            member,
            role,
            give=action == "give",
        )
        await interaction.followup.send(text, ephemeral=True, allowed_mentions=NO_MENTIONS)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Roles(bot))