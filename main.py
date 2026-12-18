"""Pip, le bot du serveur Discord d'Open-Pokko."""
import logging, os, sys
import discord
from discord import app_commands
from discord.ext import commands
from common import *
from github import GitHub

log = logging.getLogger("pip")

class Pip(commands.Bot):
    def __init__(self):
        wants = discord.Intents(guilds=True, members=True, moderation=True, messages=True, message_content=True)
        super().__init__(command_prefix=commands.when_mentioned, help_command=None, intents=wants, max_messages=5000,
                         allowed_mentions=discord.AllowedMentions(everyone=False, roles=False, users=True, replied_user=False))
        self.store, self.github, self.routes, self.home = Store(), GitHub(), {}, None
        self.home_id = int(os.environ["DISCORD_GUILD_ID"]); self.tree.error(self.oops)

    async def setup_hook(self):
        for name in ("contribute", "welcome", "moderation", "journal", "feed"): await self.load_extension(name)
        guild = discord.Object(self.home_id); self.tree.copy_global_to(guild=guild); self.tree.clear_commands(guild=None)
        log.info("%d commandes", len(await self.tree.sync(guild=guild)))

    async def on_ready(self):
        self.home = self.get_guild(self.home_id)
        if not self.home: log.error("Pip n'est pas sur le serveur %s", self.home_id); return
        missing = [n for n in ("general", "announcements", "github", "requests", "logs", "mod-log") if not channel(self.home, n)] + [n for n in (*STAFF, "Contributor", "Verified") if not role(self.home, n)]
        high = [r.name for r in self.home.roles if r > self.home.me.top_role and not r.managed]
        log.info("En ligne : %s sur %s, %d membres, GitHub %s", self.user, self.home.name, self.home.member_count, "branché" if self.github.ready else "pas encore branché")
        if missing: log.warning("Il manque : %s (relance creer_discord.py)", ", ".join(missing))
        if high: log.warning("Rôles au-dessus de Pip : %s", ", ".join(high))

    async def on_interaction(self, interaction):
        """Les boutons et menus : « pip:action:argument ». Rien à retenir, ils marchent donc encore après un redémarrage."""
        if interaction.type != discord.InteractionType.component: return
        app, _, rest = interaction.data.get("custom_id", "").partition(":"); name, *args = rest.split(":")
        if app != "pip" or name not in self.routes or not self.home: return
        try: await self.routes[name](interaction, *args)
        except Exception as e: await self.oops(interaction, e)

    async def oops(self, interaction, error):
        error = getattr(error, "original", error)
        if isinstance(error, discord.NotFound) and error.code in (10062, 10008): return  # la personne est partie, ou le message
        log.error("interaction", exc_info=error)
        text = tr(interaction, "Discord won't let me do that. My role is probably too low.", "Discord ne me laisse pas faire. Mon rôle est sans doute trop bas.") if isinstance(error, discord.Forbidden) else tr(interaction, "Oops, I tripped. Try again in a moment.", "Oups, j'ai trébuché. Réessaie dans un instant.")
        try: await tell(interaction, text, color=RED)
        except discord.HTTPException: pass

    async def note(self, guild, icon, title, text, color=GREY, thumbnail=None):
        hall = channel(guild, "logs") if guild else None
        if not hall: return
        embed = card(cut(text, 4000), title=f"{icon} {title}", color=color, timestamp=discord.utils.utcnow())
        if thumbnail: embed.set_thumbnail(url=thumbnail)
        try: await hall.send(embed=embed, allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException as e: log.warning("journal: %s", e)

    async def give(self, member, r, why):
        if r in getattr(member, "roles", [r]): return
        try: await member.add_roles(r, reason=why)
        except discord.HTTPException as e: log.warning("rôle %s: %s", r, e)
    async def take(self, member, r, why):
        if r not in getattr(member, "roles", []): return
        try: await member.remove_roles(r, reason=why)
        except discord.HTTPException as e: log.warning("rôle %s: %s", r, e)

    async def close(self): await self.github.close(); await super().close()

if __name__ == "__main__":
    discord.utils.setup_logging(level=logging.INFO)
    try: Pip().run(os.environ["DISCORD_TOKEN"], log_handler=None)
    except discord.PrivilegedIntentsRequired: sys.exit("Active « Server Members » et « Message Content » dans le portail Discord → Bot.")
    except discord.LoginFailure: sys.exit("Token Discord refusé.")
