"""L'arrivée : carte de bienvenue, message privé, choix des rôles, accueil dans les forums, statut de Pip."""
import asyncio, io, itertools, logging
import discord
from discord import app_commands
from discord.ext import commands, tasks
from fontTools.ttLib import TTFont
from PIL import Image, ImageDraw, ImageFont
from common import *

log = logging.getLogger("pip.welcome")
GREEN = discord.ButtonStyle.success
FONT = HERE / "assets/Geist.ttf"
GLYPHS = set(TTFont(FONT).getBestCmap())

def draw_card(name, fallback, avatar):
    """La carte « Welcome » : la photo de la personne, son nom, et la bande en bas."""
    img = Image.open(HERE / "assets/card.png").convert("RGB"); S = 4
    face = Image.open(io.BytesIO(avatar)).convert("RGB").resize((168, 168), Image.Resampling.LANCZOS)
    mask = Image.new("L", (168 * S, 168 * S)); ImageDraw.Draw(mask).ellipse((0, 0, 168 * S - 1, 168 * S - 1), fill=255)
    img.paste(face, (56, 64), mask.resize((168, 168), Image.Resampling.LANCZOS))
    readable = lambda text: "".join(c for c in text if ord(c) in GLYPHS).strip()
    name = readable(name); name = name if any(c.isalnum() for c in name) else readable(fallback) or "you"
    def font(size, weight): f = ImageFont.truetype(str(FONT), size); f.set_variation_by_axes([weight]); return f
    pen = ImageDraw.Draw(img); size = 64
    while size > 34 and pen.textlength(name, font(size, 650)) > 690: size -= 2
    if pen.textlength(name, font(size, 650)) > 690:
        while pen.textlength(name + "…", font(size, 650)) > 690: name = name[:-1]
        name += "…"
    pen.text((262, 112), "Welcome to the crew,", font=font(30, 450), fill="#A1A1AA", anchor="ls")
    pen.text((260, 182), name, font=font(size, 650), fill="#F5F5F5", anchor="ls")
    out = io.BytesIO(); img.save(out, "PNG"); out.seek(0)
    return out

class Welcome(commands.Cog):
    def __init__(self, bot):
        self.bot, self.db = bot, bot.store
        bot.routes |= {"roles": self.pick_roles, "setroles": self.set_roles, "solved": self.solve}
        self.turn = itertools.count(); self.greeted = set()

    async def cog_load(self): self.mood.start()
    async def cog_unload(self): self.mood.cancel()

    # ── Arrivée ──
    @commands.Cog.listener()
    async def on_member_join(self, member):
        if member.guild == self.bot.home and not member.bot and not member.pending: await self.greet(member)
    @commands.Cog.listener()
    async def on_member_update(self, before, after):  # les règles viennent d'être acceptées
        if after.guild == self.bot.home and before.pending and not after.pending and not after.bot: await self.greet(after)

    async def greet(self, member):
        if member.id in self.greeted: return
        self.greeted.add(member.id); guild = member.guild
        try: picture = discord.File(await asyncio.to_thread(draw_card, member.display_name, member.name, await member.display_avatar.replace(size=256, static_format="png").read()), "welcome.png")
        except Exception: log.exception("card"); picture = None
        if hall := channel(guild, "general"):
            embed = card(f"{emoji(guild, 'pip_happy')} {member.mention} just joined! Say hi, and tell us what your first Pok would do.")
            if picture: embed.set_image(url="attachment://welcome.png")
            await hall.send(embed=embed, **({"file": picture} if picture else {}), view=buttons(("Get my roles", "pip:roles", None, "🎭"), ("Contribute", "pip:pick", GREEN, "🛠️")))
        await dm(member, embed=card(
            f"I'm **Pip**, I look after the Open-Pokko server. {emoji(guild, 'pip_wink')}\n\n"
            f"💬 Chat in {link('general', guild)}, or in French in {link('français', guild)}\n🛟 Stuck? {link('help', guild)}\n🎨 Show your Poks in {link('show-your-pok', guild)}\n"
            f"🛠️ Want to contribute? Link your GitHub account with the button below, pick an issue, and a maintainer will answer you.\n\n"
            f"The team will never ask you for a password, a key or a token.\n\n*Tu parles français ? Moi aussi : mets ton Discord en français et je te réponds en français.*",
            title=f"Hi {safe(member.display_name)}!").set_thumbnail(url=self.bot.user.display_avatar.url),
            view=buttons(("Link my GitHub", "pip:verify", GREEN), ("My roles", "pip:roles"), ("Install Open-Pokko", f"https://github.com/{ORG}/open-pokko#quick-start")))

    # ── Rôles à la carte ──
    async def pick_roles(self, interaction):
        guild = self.bot.home; member = guild.get_member(interaction.user.id)
        if not member: return
        fr = str(interaction.locale).startswith("fr"); have = {r.name for r in member.roles}
        menu = discord.ui.Select(custom_id="pip:setroles", min_values=0, max_values=len(INTERESTS), placeholder=tr(interaction, "Pick your roles", "Choisis tes rôles"), options=[
            discord.SelectOption(label=n, value=n, emoji=emoji(guild, e), description=f if fr else d, default=n in have) for n, e, d, f in INTERESTS])
        view = discord.ui.View(timeout=None); view.add_item(menu)
        await tell(interaction, tr(interaction, "Tick what you like, untick what you don't.", "Coche ce qui te parle, décoche le reste."), view=view)

    async def set_roles(self, interaction):
        guild = self.bot.home; member = guild.get_member(interaction.user.id)
        if not member: return
        await interaction.response.defer()
        want = set(interaction.data["values"]); have = {r.name for r in member.roles}
        ours = [role(guild, n) for n, *_ in INTERESTS]
        add, remove = [r for r in ours if r and r.name in want - have], [r for r in ours if r and r.name in have - want]
        if add: await member.add_roles(*add, reason="Picked by the member")
        if remove: await member.remove_roles(*remove, reason="Picked by the member")
        names = ", ".join(f"**{n}**" for n, *_ in INTERESTS if n in want)
        await interaction.edit_original_response(embed=card(tr(interaction, f"Done! {names or 'No roles for now.'}", f"C'est fait ! {names or 'Aucun rôle pour le moment.'}"), color=MINT), view=None)

    # ── Forums ──
    @commands.Cog.listener()
    async def on_thread_create(self, thread):
        if not isinstance(thread.parent, discord.ForumChannel) or thread.guild != self.bot.home: return
        await asyncio.sleep(2)  # Discord refuse parfois d'écrire avant le premier message
        try:
            if bare(thread.parent.name) == "help":
                await thread.send(embed=card("Thanks for the details! While you wait: your version, your system, your AI model and the exact error help a lot. **Hide your keys.**\nOnce it works, click the button.\n\n*Une fois réglé, clique sur le bouton.*"), view=buttons(("Solved", "pip:solved", GREEN, "✅")))
            elif bare(thread.parent.name) == "join-the-crew" and not self.db.person(thread.owner_id or 0):
                await thread.send(embed=card(f"Nice to meet you! {emoji(thread.guild, 'pip_love')}\nLink your GitHub account, then pick the issue you want. A maintainer will come and talk with you here.\n\n*Relie ton compte GitHub, puis choisis ton issue.*"),
                                  view=buttons(("Link my GitHub", "pip:verify", GREEN), ("Pick an issue", "pip:pick")))
        except discord.HTTPException as e: log.warning("thread: %s", e)

    async def solve(self, interaction):
        thread = interaction.channel
        if not isinstance(thread, discord.Thread) or not isinstance(thread.parent, discord.ForumChannel): return await tell(interaction, tr(interaction, "This only works in a help post.", "Ça marche seulement dans un post d'aide."), color=AMBER)
        if interaction.user.id != thread.owner_id and not is_staff(interaction.user):
            return await tell(interaction, tr(interaction, "Only the person who asked, or the team, can close this.", "Seule la personne qui a posé la question, ou l'équipe, peut fermer."), color=AMBER)
        await interaction.response.send_message(embed=card(f"{emoji(self.bot.home, 'pip_yes')} Solved! Thanks everyone.", color=MINT))
        tag = discord.utils.find(lambda t: t.name.lower() == "solved", thread.parent.available_tags)
        tags = list(thread.applied_tags)
        if tag and tag not in tags: tags = [tag, *tags][:5]
        await thread.edit(applied_tags=tags, archived=True)

    @app_commands.command(description="Mark this help post as solved")
    async def solved(self, interaction): await self.solve(interaction)
    @app_commands.command(description="Choose your roles and notifications")
    async def roles(self, interaction): await self.pick_roles(interaction)

    # ── Statut ──
    @tasks.loop(minutes=5)
    async def mood(self):
        guild = self.bot.home
        if not guild: return
        text = self.db.get("status")
        if not text:
            free = sum(len([i for i in items if not i["assignees"] and "pull_request" not in i]) for _, items in self.bot.github.cache.values())
            ideas = ["🍊 Raising Poks · /help", f"👀 Watching over {len(REPOS)} repos", "🌱 Growing a leaf", "💤 Not sleeping, just blinking"] + ([f"🛠️ {free} issues to pick · /contribute"] if free > 1 else [])
            text = ideas[next(self.turn) % len(ideas)]
        await self.bot.change_presence(status=discord.Status.online, activity=discord.CustomActivity(name=cut(text, 128)))
    @mood.before_loop
    async def before(self): await self.bot.wait_until_ready()

    @app_commands.command(name="status", description="Change my status. Empty: I choose myself.")
    @app_commands.default_permissions(manage_guild=True)
    async def set_status(self, interaction, text: app_commands.Range[str, 0, 128] = ""):
        if not is_maintainer(interaction.user): return await tell(interaction, "Only maintainers can do that.", color=RED)
        self.db.set("status", text.strip()); self.mood.restart()
        await tell(interaction, tr(interaction, "Done.", "C'est fait."), color=MINT)

    @app_commands.command(description="What I can do")
    async def help(self, interaction):
        fr = str(interaction.locale).startswith("fr")
        text = ("**Contribuer**\n`/verify` relier ton GitHub · `/contribute` choisir une issue · `/mywork` ce que tu fais · `/whois` le GitHub de quelqu'un · `/unlink` tout oublier\n\n**Ici**\n`/roles` tes rôles · `/solved` fermer ton post d'aide\nUn message gênant ? Clic droit → Applications → **Report to the team**" if fr else
                "**Contribute**\n`/verify` link your GitHub · `/contribute` pick an issue · `/mywork` what you're on · `/whois` someone's GitHub · `/unlink` forget me\n\n**Here**\n`/roles` your roles · `/solved` close your help post\nA message bothers you? Right click → Apps → **Report to the team**")
        if is_staff(interaction.user):
            text += ("\n\n**Équipe**\n" if fr else "\n\n**Team**\n") + "`/warn` `/warnings` `/unwarn` `/mute` `/unmute` `/kick` `/ban` `/unban` `/clear` `/slowmode` `/lock` `/unlock` `/role` `/announce` `/status`"
        await tell(interaction, text, title="Pip")

async def setup(bot): await bot.add_cog(Welcome(bot))
