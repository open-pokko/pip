"""La modération : sanctions, ménage, signalements, rôles, annonces."""
import datetime as dt, re, time
import discord
from discord import app_commands
from discord.ext import commands
from common import *

DANGER = discord.ButtonStyle.danger
perm = app_commands.default_permissions

def length(text):
    """« 10m », « 2h », « 1d12h » → durée, de 1 minute à 28 jours (limite de Discord)."""
    parts = re.findall(r"(\d+)\s*([mhdjw])", text.lower())
    if not parts or re.sub(r"(\d+)\s*([mhdjw])", "", text.lower()).strip(): return None
    total = sum(int(n) * {"m": 60, "h": 3600, "d": 86400, "j": 86400, "w": 604800}[u] for n, u in parts)
    return dt.timedelta(seconds=total) if 60 <= total <= 28 * 86400 else None

class Announce(discord.ui.Modal, title="New announcement"):
    head = discord.ui.TextInput(label="Title", max_length=200)
    text = discord.ui.TextInput(label="Text (Markdown works)", style=discord.TextStyle.paragraph, max_length=3500)
    def __init__(self, cog, ping, image): super().__init__(timeout=1800); self.cog, self.ping, self.image = cog, ping, image
    async def on_submit(self, interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        hall = channel(interaction.guild, "announcements")
        if not hall: return await tell(interaction, "No announcements channel.", color=RED)
        target = role(interaction.guild, self.ping) if self.ping not in ("nobody", "everyone") else None
        embed = card(self.text.value, title=self.head.value)
        file = await self.image.to_file() if self.image else None
        if file: embed.set_image(url=f"attachment://{file.filename}")
        sent = await hall.send("@everyone" if self.ping == "everyone" else target.mention if target else None, embed=embed, **({"file": file} if file else {}),
                               allowed_mentions=discord.AllowedMentions(everyone=self.ping == "everyone", roles=[target] if target else False))
        if hall.is_news():
            try: await sent.publish()
            except discord.HTTPException: pass
        await tell(interaction, f"[Posted]({sent.jump_url}).", color=MINT)

class Moderation(commands.Cog):
    def __init__(self, bot):
        self.bot, self.db = bot, bot.store
        bot.routes |= {"rdel": self.report_delete, "rmute": self.report_mute, "rok": self.report_close}
        self.menu = app_commands.ContextMenu(name="Report to the team", callback=self.report); bot.tree.add_command(self.menu)
    async def cog_unload(self): self.bot.tree.remove_command(self.menu.name)

    async def may(self, interaction, right, target=None):
        """Vérifie le droit de la personne, puis que la cible est bien en dessous d'elle et de Pip."""
        me, who, guild = interaction.guild.me, interaction.user, interaction.guild
        problem = None
        if not getattr(interaction.permissions, right): problem = tr(interaction, "You can't do that.", "Tu n'as pas le droit de faire ça.")
        elif isinstance(target, discord.Member):
            if target == who: problem = tr(interaction, "Not on yourself!", "Pas sur toi !")
            elif target == me: problem = tr(interaction, "Hey, that's me!", "Hé, c'est moi !")
            elif target == guild.owner or (who != guild.owner and target.top_role >= who.top_role): problem = tr(interaction, "This person has the same rank as you, or higher.", "Cette personne a le même rang que toi, ou plus.")
            elif target.top_role >= me.top_role: problem = tr(interaction, "This person's role is above mine.", "Le rôle de cette personne est au-dessus du mien.")
        if problem: await tell(interaction, problem, color=RED)
        return not problem

    async def punish(self, interaction, member, verb, icon, reason, act, color=RED, extra=""):
        """Prévient la personne, agit, note dans le journal."""
        await interaction.response.defer(ephemeral=True, thinking=True)
        # Avant d'agir : après une expulsion, on ne peut plus lui écrire.
        try: note = await member.send(embed=card(f"You have been **{verb}** on **{interaction.guild.name}**{extra}.\n**Why:** {safe(reason)}", color=color)) if await self.reachable(member) else None
        except discord.HTTPException: note = None  # messages privés fermés : la sanction s'applique quand même
        try: await act()
        except discord.HTTPException as e:
            if note: await note.delete()
            return await tell(interaction, f"Discord refused: {safe(e.text)}", color=RED)
        await self.bot.note(interaction.guild, icon, verb.capitalize(), f"{member.mention} ({safe(member)}){extra}\n**Why** {safe(reason)}\n**By** {interaction.user.mention}", color)
        await tell(interaction, f"{icon} {member.mention}: {verb}{extra}." + ("" if note else tr(interaction, " Their private messages are closed, they weren't told.", " Ses messages privés sont fermés, la personne n'a pas été prévenue.")), color=MINT)

    async def reachable(self, member):
        try: await member.create_dm(); return not member.bot and bool(member.mutual_guilds)
        except discord.HTTPException: return False

    @app_commands.command(description="Ban someone")
    @app_commands.describe(delete_days="Also delete their messages from the last days")
    @perm(ban_members=True)
    async def ban(self, interaction, member: discord.Member, reason: app_commands.Range[str, 3, 400], delete_days: app_commands.Range[int, 0, 7] = 0):
        if await self.may(interaction, "ban_members", member):
            await self.punish(interaction, member, "banned", "🔨", reason, lambda: member.ban(reason=f"{interaction.user}: {reason}", delete_message_seconds=delete_days * 86400))

    @app_commands.command(description="Lift a ban")
    @perm(ban_members=True)
    async def unban(self, interaction, user: str):
        if not await self.may(interaction, "ban_members"): return
        await interaction.response.defer(ephemeral=True, thinking=True)
        try: who = await self.bot.fetch_user(int(user)); await interaction.guild.unban(who, reason=str(interaction.user))
        except (ValueError, discord.HTTPException): return await tell(interaction, tr(interaction, "This person isn't banned.", "Cette personne n'est pas bannie."), color=AMBER)
        await self.bot.note(interaction.guild, "🕊️", "Unbanned", f"{who.mention} ({safe(who)})\n**By** {interaction.user.mention}", MINT)
        await tell(interaction, f"🕊️ {who.mention}", color=MINT)
    @unban.autocomplete("user")
    async def banned(self, interaction, current):
        if not interaction.permissions.ban_members: return []
        return [app_commands.Choice(name=cut(f"{b.user}: {b.reason or '-'}", 100), value=str(b.user.id)) async for b in interaction.guild.bans(limit=200) if current.lower() in str(b.user).lower()][:25]

    @app_commands.command(description="Kick someone")
    @perm(kick_members=True)
    async def kick(self, interaction, member: discord.Member, reason: app_commands.Range[str, 3, 400]):
        if await self.may(interaction, "kick_members", member):
            await self.punish(interaction, member, "kicked", "👢", reason, lambda: member.kick(reason=f"{interaction.user}: {reason}"))

    @app_commands.command(description="Stop someone from writing and talking for a while")
    @app_commands.describe(duration="10m, 2h, 1d… up to 28d")
    @perm(moderate_members=True)
    async def mute(self, interaction, member: discord.Member, duration: str, reason: app_commands.Range[str, 3, 400]):
        span = length(duration)
        if not span: return await tell(interaction, tr(interaction, "Duration: `10m`, `2h`, `1d`… from 1 minute to 28 days.", "Durée : `10m`, `2h`, `1j`… d'une minute à 28 jours."), color=AMBER)
        if await self.may(interaction, "moderate_members", member):
            await self.punish(interaction, member, "muted", "🔇", reason, lambda: member.timeout(span, reason=f"{interaction.user}: {reason}"), AMBER, f" until {discord.utils.format_dt(discord.utils.utcnow() + span)}")

    @app_commands.command(description="Let someone talk again")
    @perm(moderate_members=True)
    async def unmute(self, interaction, member: discord.Member):
        if not await self.may(interaction, "moderate_members", member): return
        await member.timeout(None, reason=str(interaction.user))
        await self.bot.note(interaction.guild, "🔊", "Unmuted", f"{member.mention}\n**By** {interaction.user.mention}", MINT)
        await tell(interaction, f"🔊 {member.mention}", color=MINT)

    @app_commands.command(description="Warn someone. The third warning also mutes them for an hour.")
    @perm(moderate_members=True)
    async def warn(self, interaction, member: discord.Member, reason: app_commands.Range[str, 3, 400]):
        if not await self.may(interaction, "moderate_members", member): return
        async def act():
            self.db.run("INSERT INTO warnings (user_id, mod_id, reason, at) VALUES (?, ?, ?, ?)", member.id, interaction.user.id, reason, time.time())
            if count % 3 == 0: await member.timeout(dt.timedelta(hours=1), reason=f"{count} warnings")
        count = self.db.one("SELECT COUNT(*) n FROM warnings WHERE user_id = ?", member.id)["n"] + 1
        await self.punish(interaction, member, "warned", "⚠️", reason, act, AMBER, f" (warning {count}" + (", muted for 1 hour)" if count % 3 == 0 else ")"))

    @app_commands.command(description="Someone's warnings")
    @perm(moderate_members=True)
    async def warnings(self, interaction, member: discord.Member):
        if not await self.may(interaction, "moderate_members"): return
        rows = self.db.all("SELECT * FROM warnings WHERE user_id = ? ORDER BY id DESC LIMIT 15", member.id)
        await tell(interaction, "\n".join(f"`{r['id']}` <t:{int(r['at'])}:d> {safe(cut(r['reason'], 150))} · <@{r['mod_id']}>" for r in rows) or tr(interaction, "No warnings.", "Aucun avertissement."), title=cut(str(member), 100))

    @app_commands.command(description="Remove a warning (its number is in /warnings)")
    @perm(moderate_members=True)
    async def unwarn(self, interaction, number: int):
        if not await self.may(interaction, "moderate_members"): return
        row = self.db.one("SELECT * FROM warnings WHERE id = ?", number)
        if not row or row["user_id"] == interaction.user.id: return await tell(interaction, tr(interaction, "I can't remove that one.", "Je ne peux pas retirer celui-là."), color=AMBER)
        self.db.run("DELETE FROM warnings WHERE id = ?", number)
        await self.bot.note(interaction.guild, "🧽", "Warning removed", f"<@{row['user_id']}>: {safe(row['reason'])}\n**By** {interaction.user.mention}", MINT)
        await tell(interaction, tr(interaction, "Removed.", "Retiré."), color=MINT)

    @app_commands.command(description="Delete recent messages here")
    @app_commands.describe(amount="How many messages to look at", member="Only this person's messages")
    @perm(manage_messages=True)
    async def clear(self, interaction, amount: app_commands.Range[int, 1, 200], member: discord.Member = None):
        if not await self.may(interaction, "manage_messages"): return
        await interaction.response.defer(ephemeral=True, thinking=True)
        gone = await interaction.channel.purge(limit=amount, check=lambda m: not m.pinned and (not member or m.author == member), reason=str(interaction.user))
        await self.bot.note(interaction.guild, "🧹", "Messages cleared", f"{len(gone)} in {interaction.channel.mention}" + (f", from {member.mention}" if member else "") + f"\n**By** {interaction.user.mention}", AMBER)
        await tell(interaction, f"🧹 {len(gone)}", color=MINT)

    @app_commands.command(description="Slow this channel down (0 to stop)")
    @perm(manage_channels=True)
    async def slowmode(self, interaction, seconds: app_commands.Range[int, 0, 21600]):
        if not await self.may(interaction, "manage_channels"): return
        await interaction.channel.edit(slowmode_delay=seconds, reason=str(interaction.user))
        await self.bot.note(interaction.guild, "🐌", "Slow mode", f"{interaction.channel.mention}: {seconds} s\n**By** {interaction.user.mention}", AMBER)
        await tell(interaction, f"🐌 {seconds} s", color=MINT)

    async def door(self, interaction, closed):
        here = interaction.channel
        if isinstance(here, discord.Thread): 
            await interaction.response.send_message(embed=card("🔒" if closed else "🔓")); return await here.edit(locked=closed, archived=False)
        rule, key = here.overwrites_for(interaction.guild.default_role), f"locked:{here.id}"
        if closed == (self.db.get(key) is not None and self.db.get(key) != ""): return await tell(interaction, tr(interaction, "Already done.", "C'est déjà le cas."), color=AMBER)
        if closed:
            # On retient le réglage d'avant, pour ne pas ouvrir un salon qui était déjà en lecture seule.
            before = rule.send_messages; rule.send_messages = False
        else: before = ""; rule.send_messages = {"True": True, "False": False}.get(self.db.get(key))
        await here.set_permissions(interaction.guild.default_role, overwrite=None if rule.is_empty() else rule, reason=str(interaction.user))
        self.db.set(key, before)
        await self.bot.note(interaction.guild, "🔒" if closed else "🔓", "Channel locked" if closed else "Channel unlocked", f"{here.mention}\n**By** {interaction.user.mention}", AMBER if closed else MINT)
        await interaction.response.send_message(embed=card("🔒 This channel is closed for now." if closed else "🔓 Open again!", color=AMBER if closed else MINT))

    @app_commands.command(description="Close this channel for now")
    @perm(manage_channels=True)
    async def lock(self, interaction):
        if await self.may(interaction, "manage_channels"): await self.door(interaction, True)
    @app_commands.command(description="Open this channel again")
    @perm(manage_channels=True)
    async def unlock(self, interaction):
        if await self.may(interaction, "manage_channels"): await self.door(interaction, False)

    @app_commands.command(name="role", description="Give or take a role")
    @app_commands.choices(action=[app_commands.Choice(name="give", value="give"), app_commands.Choice(name="take", value="take")])
    @perm(manage_roles=True)
    async def role_(self, interaction, action: str, member: discord.Member, role: discord.Role):
        if not await self.may(interaction, "manage_roles"): return
        who, guild = interaction.user, interaction.guild
        if role.managed or role.is_default() or role >= guild.me.top_role or (who != guild.owner and role >= who.top_role):
            return await tell(interaction, tr(interaction, "This role is too high for you or for me.", "Ce rôle est trop haut pour toi ou pour moi."), color=RED)
        await (member.add_roles if action == "give" else member.remove_roles)(role, reason=str(who))
        await tell(interaction, f"{member.mention} {'+' if action == 'give' else '−'} {role.mention}", color=MINT)  # le journal le note tout seul

    @app_commands.command(description="Write an announcement")
    @app_commands.choices(ping=[app_commands.Choice(name=n, value=n) for n in ("nobody", "Releases", "Contributor", "everyone")])
    @perm(manage_guild=True)
    async def announce(self, interaction, ping: str = "nobody", image: discord.Attachment = None):
        if not is_maintainer(interaction.user): return await tell(interaction, "Only maintainers can do that.", color=RED)
        if image and not (image.content_type or "").startswith("image/"): return await tell(interaction, "That's not an image.", color=AMBER)
        await interaction.response.send_modal(Announce(self, ping, image))

    # ── Signalements ──
    async def report(self, interaction, message: discord.Message):
        if message.author == interaction.user or message.author == self.bot.user: return await tell(interaction, tr(interaction, "Nothing to report here.", "Rien à signaler ici."), color=AMBER)
        key = f"report:{message.id}"
        if not self.db.get(key):
            desk = channel(self.bot.home, "mod-log"); staff = role(self.bot.home, "Moderator")
            if not desk: return await tell(interaction, "The team's channel is missing.", color=RED)
            embed = card(f">>> {cut(message.content, 1500) or '*(no text)*'}", title="Reported message", color=RED, timestamp=message.created_at)
            embed.add_field(name="From", value=message.author.mention).add_field(name="In", value=message.channel.mention).add_field(name="Reported by", value=interaction.user.mention)
            if message.attachments: embed.add_field(name="Files", value=cut("\n".join(a.filename for a in message.attachments), 1000), inline=False)
            at = f"{message.channel.id}:{message.id}"
            await desk.send(staff.mention if staff else None, embed=embed, allowed_mentions=discord.AllowedMentions(roles=True), view=buttons(
                ("Delete", f"pip:rdel:{at}", DANGER), ("Mute 1 hour", f"pip:rmute:{message.author.id}", DANGER), ("Nothing wrong", f"pip:rok"), ("See it", message.jump_url)))
            self.db.set(key, 1)
        await tell(interaction, tr(interaction, "Thank you. The team will have a look, and nobody else knows you reported it.", "Merci. L'équipe va regarder, et personne d'autre ne sait que c'est toi."), color=MINT)

    async def handled(self, interaction, text, color):
        embed = interaction.message.embeds[0]; embed.color = color
        embed.set_footer(text=f"{(embed.footer.text + ' · ') if embed.footer.text else ''}{text} by {interaction.user.display_name}")
        await interaction.response.edit_message(content=None, embed=embed)
    async def report_delete(self, interaction, cid, mid):
        if not is_staff(interaction.user): return
        try: await self.bot.get_partial_messageable(int(cid)).get_partial_message(int(mid)).delete()
        except discord.NotFound: pass
        await self.handled(interaction, "deleted", GREY)
    async def report_mute(self, interaction, uid):
        member = interaction.guild.get_member(int(uid))
        if not is_staff(interaction.user): return
        if not member: return await tell(interaction, "This person left.", color=AMBER)
        if await self.may(interaction, "moderate_members", member):
            await member.timeout(dt.timedelta(hours=1), reason=f"Report, {interaction.user}"); await self.handled(interaction, "muted 1 hour", AMBER)
    async def report_close(self, interaction):
        if is_staff(interaction.user): await self.handled(interaction, "closed", GREY)

async def setup(bot): await bot.add_cog(Moderation(bot))
