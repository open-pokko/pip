"""Le journal : ce qui se passe sur le serveur, dans #logs (équipe seulement)."""
import asyncio, datetime as dt
import discord
from discord.ext import commands
from common import *

class Journal(commands.Cog):
    def __init__(self, bot): self.bot = bot
    def here(self, thing):
        """Seulement ce serveur, et pas les salons de l'équipe (sinon le journal se raconte lui-même)."""
        return thing and thing == self.bot.home
    def private(self, where): return bare(getattr(where, "name", "")) in ("logs", "mod-log", "requests", "staff")
    async def note(self, *args, **kwargs): await self.bot.note(self.bot.home, *args, **kwargs)

    async def author(self, action, target_id):
        """Qui a fait ça ? Discord le dit dans son journal d'audit, parfois une seconde plus tard."""
        await asyncio.sleep(1.5)
        try:
            async for e in self.bot.home.audit_logs(limit=6, action=action):
                if e.target and e.target.id == target_id and (discord.utils.utcnow() - e.created_at).total_seconds() < 15: return e
        except discord.HTTPException: pass
        return None

    @commands.Cog.listener()
    async def on_member_join(self, m):
        if not self.here(m.guild): return
        days = (discord.utils.utcnow() - m.created_at).days
        await self.note("📥", "Joined", f"{m.mention} ({safe(m)})\n**Account** {discord.utils.format_dt(m.created_at, 'R')}" + ("\n⚠️ Very recent account" if days < 7 else ""), AMBER if days < 7 else MINT, thumbnail=m.display_avatar.url)
    @commands.Cog.listener()
    async def on_member_remove(self, m):
        if not self.here(m.guild): return
        entry = await self.author(discord.AuditLogAction.kick, m.id)
        if entry and entry.user != self.bot.user: return await self.note("👢", "Kicked", f"{m.mention} ({safe(m)})\n**By** {entry.user.mention}\n**Why** {safe(entry.reason or '-')}", RED)
        roles = ", ".join(r.mention for r in m.roles if not r.is_default())
        await self.note("📤", "Left", f"{m.mention} ({safe(m)})" + (f"\n**Roles** {roles}" if roles else ""), GREY, thumbnail=m.display_avatar.url)
    @commands.Cog.listener()
    async def on_member_ban(self, guild, user):
        if not self.here(guild): return
        entry = await self.author(discord.AuditLogAction.ban, user.id)
        if entry and entry.user == self.bot.user: return  # déjà noté par /ban
        await self.note("🔨", "Banned", f"{user.mention} ({safe(user)})" + (f"\n**By** {entry.user.mention}\n**Why** {safe(entry.reason or '-')}" if entry else ""), RED)
    @commands.Cog.listener()
    async def on_member_unban(self, guild, user):
        if not self.here(guild): return
        entry = await self.author(discord.AuditLogAction.unban, user.id)
        if not entry or entry.user != self.bot.user: await self.note("🕊️", "Unbanned", f"{user.mention} ({safe(user)})" + (f"\n**By** {entry.user.mention}" if entry else ""), MINT)
    @commands.Cog.listener()
    async def on_member_update(self, a, b):
        if not self.here(b.guild): return
        plus, minus = [r.mention for r in b.roles if r not in a.roles], [r.mention for r in a.roles if r not in b.roles]
        if plus or minus: await self.note("🎭", "Roles changed", f"{b.mention}" + (f"\n**+** {', '.join(plus)}" if plus else "") + (f"\n**−** {', '.join(minus)}" if minus else ""), VIOLET)
        if a.nick != b.nick: await self.note("🏷️", "Name changed", f"{b.mention}: {safe(a.display_name)} → {safe(b.display_name)}", GREY)
        if a.timed_out_until != b.timed_out_until and b.is_timed_out():
            entry = await self.author(discord.AuditLogAction.member_update, b.id)
            if entry and entry.user != self.bot.user: await self.note("🔇", "Muted", f"{b.mention} until {discord.utils.format_dt(b.timed_out_until)}\n**By** {entry.user.mention}", AMBER)

    @commands.Cog.listener()
    async def on_raw_message_delete(self, p):
        if p.guild_id != getattr(self.bot.home, "id", 0): return
        m, where = p.cached_message, self.bot.home.get_channel_or_thread(p.channel_id)
        if self.private(where) or (m and m.author.bot): return
        place = f"<#{p.channel_id}>"
        if not m: return await self.note("🗑️", "Message deleted", f"In {place}. Too old for me to know what it said.", GREY)
        files = "\n**Files** " + ", ".join(safe(a.filename) for a in m.attachments) if m.attachments else ""
        await self.note("🗑️", "Message deleted", f"{m.author.mention} in {place}{files}\n>>> {cut(m.content, 1800) or '*(no text)*'}", RED)
    @commands.Cog.listener()
    async def on_raw_bulk_message_delete(self, p):
        if p.guild_id == getattr(self.bot.home, "id", 0): await self.note("🗑️", "Messages deleted", f"{len(p.message_ids)} in <#{p.channel_id}>", RED)
    @commands.Cog.listener()
    async def on_message_edit(self, a, b):
        if not self.here(b.guild) or b.author.bot or a.content == b.content or self.private(b.channel): return
        await self.note("✏️", "Message edited", f"{b.author.mention} in {b.channel.mention} · [see it]({b.jump_url})\n**Before**\n{cut(a.content, 900) or '-'}\n**After**\n{cut(b.content, 900) or '-'}", SKY)

    @commands.Cog.listener()
    async def on_guild_channel_create(self, c):
        if self.here(c.guild): await self.note("➕", "Channel created", f"{c.mention} ({safe(c.name)})", MINT)
    @commands.Cog.listener()
    async def on_guild_channel_delete(self, c):
        if self.here(c.guild): await self.note("➖", "Channel deleted", safe(c.name), RED)
    @commands.Cog.listener()
    async def on_guild_role_create(self, r):
        if self.here(r.guild): await self.note("➕", "Role created", r.mention, MINT)
    @commands.Cog.listener()
    async def on_guild_role_delete(self, r):
        if self.here(r.guild): await self.note("➖", "Role deleted", safe(r.name), RED)
    @commands.Cog.listener()
    async def on_guild_role_update(self, a, b):
        if self.here(b.guild) and a.permissions != b.permissions:
            new = [n for (n, x), (_, y) in zip(a.permissions, b.permissions) if y and not x]
            await self.note("🔑", "Role permissions changed", b.mention + (f"\n**+** {', '.join(new)}" if new else ""), AMBER)

async def setup(bot): await bot.add_cog(Journal(bot))
