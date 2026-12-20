"""Le côté contribution : relier son GitHub, choisir une issue, la demander, l'obtenir."""
import asyncio, datetime as dt, logging, sqlite3, time
import discord
from discord import app_commands
from discord.ext import commands, tasks
from common import *
from github import GitHubError

log = logging.getLogger("pip.contribute")
GREEN, DANGER, BLUE = discord.ButtonStyle.success, discord.ButtonStyle.danger, discord.ButtonStyle.primary
age = lambda iso: (dt.datetime.now(dt.timezone.utc) - dt.datetime.fromisoformat(iso.replace("Z", "+00:00"))).days
url = lambda r: f"https://github.com/{ORG}/{r['repo']}/{'pull' if r['kind'] == 'pr' else 'issues'}/{r['number']}"
ref = lambda r: f"[{r['repo']} #{r['number']}]({url(r)})"


class NameForm(Form):
    def __init__(self, cog, fr):
        super().__init__(title="Faisons connaissance" if fr else "Nice to meet you", timeout=600)
        self.cog = cog
        self.name = discord.ui.TextInput(label="Ton prénom" if fr else "Your first name", max_length=40, min_length=2, placeholder="Alex")
        self.about = discord.ui.TextInput(label="Toi, en une phrase" if fr else "You, in one sentence", max_length=300, min_length=10, style=discord.TextStyle.paragraph,
                                          placeholder="Ce que tu fais, ce qui t'a amené ici" if fr else "What you do, what brought you here")
        self.add_item(self.name); self.add_item(self.about)

    async def on_submit(self, interaction):
        name = " ".join(self.name.value.split())
        if not any(c.isalpha() for c in name) or any(c in name for c in "<>@:/\\`*#"):
            return await tell(interaction, tr(interaction, "That doesn't look like a first name. Try again?", "Ça ne ressemble pas à un prénom. Tu réessaies ?"), color=AMBER)
        await self.cog.link_github(interaction, name, self.about.value.strip())


class PlanForm(Form):
    def __init__(self, cog, repo, item, fr):
        super().__init__(title=cut(f"{repo} #{item['number']}", 45), timeout=1800)
        self.cog, self.repo, self.item = cog, repo, item
        self.plan = discord.ui.TextInput(label="Comment tu t'y prendrais ?" if fr else "How would you do it?", style=discord.TextStyle.paragraph, min_length=40, max_length=900,
                                         placeholder="Avec tes mots. Pas besoin d'être expert, les questions comptent aussi." if fr else "In your own words. No need to be an expert, questions count too.")
        self.add_item(self.plan)

    async def on_submit(self, interaction): await self.cog.send_request(interaction, self.repo, self.item, self.plan.value.strip())


class RefuseForm(Form, title="Refuse this request"):
    reason = discord.ui.TextInput(label="Why? (sent to the person)", style=discord.TextStyle.paragraph, max_length=500, required=False)
    def __init__(self, cog, rid): super().__init__(timeout=900); self.cog, self.rid = cog, rid
    async def on_submit(self, interaction): await self.cog.refuse(interaction, self.rid, self.reason.value.strip())


class Contribute(commands.Cog):
    def __init__(self, bot):
        self.bot, self.db, self.gh = bot, bot.store, bot.github
        self.linking = set()
        bot.routes |= {"verify": self.start_link, "pick": self.pick_repo, "repo": self.pick_issue, "issue": self.show_issue, "ask": self.ask,
                       "mine": self.mine, "drop": self.drop, "ok": self.approve, "no": self.refuse_form, "check": self.check_comment}

    async def cog_load(self): self.follow.start()
    async def cog_unload(self): self.follow.cancel()

    async def ready(self, interaction):
        if self.gh.ready: return True
        await tell(interaction, tr(interaction, "My GitHub account isn't set up yet. Come back soon!", "Mon compte GitHub n'est pas encore branché. Reviens bientôt !"), color=AMBER)

    # ── 1. Relier son compte ──
    async def start_link(self, interaction):
        if not await self.ready(interaction): return
        me = self.db.person(interaction.user.id)
        if me:
            return await tell(interaction, tr(interaction, f"You're already linked to **[{me['login']}](https://github.com/{me['login']})**. To change it: `/unlink`.",
                                              f"Tu es déjà relié à **[{me['login']}](https://github.com/{me['login']})**. Pour changer : `/unlink`."),
                              view=buttons((tr(interaction, "Pick an issue", "Choisir une issue"), "pip:pick", GREEN)))
        await interaction.response.send_modal(NameForm(self, str(interaction.locale).startswith("fr")))

    async def link_github(self, interaction, name, about):
        await interaction.response.defer(ephemeral=True, thinking=True)
        user = interaction.user
        if user.id in self.linking:
            return await tell(interaction, tr(interaction, "You already have a code waiting, use that one.", "Tu as déjà un code en attente, utilise celui-là."), color=AMBER)
        self.linking.add(user.id)
        try:
            try: start = await self.gh.device_start()
            except (GitHubError, OSError, asyncio.TimeoutError): start = None
            if not start: return await tell(interaction, tr(interaction, "GitHub isn't answering. Try again in a moment.", "GitHub ne répond pas. Réessaie dans un instant."), color=AMBER)
            text = tr(interaction, f"Hi **{safe(name)}**! One last step, to know this GitHub account is really yours:\n\n1. Copy this code\n# `{start['user_code']}`\n2. Open GitHub, paste it, accept\n\n-# GitHub will say \"act on your behalf\": that's its standard text for every app. I read your public profile once, then throw the access away. My code is public, see for yourself. Never enter a code that someone else sent you. Valid for 14 minutes.",
                      f"Salut **{safe(name)}** ! Dernière étape, pour être sûr que ce compte GitHub est bien le tien :\n\n1. Copie ce code\n# `{start['user_code']}`\n2. Ouvre GitHub, colle-le, accepte\n\n-# GitHub va parler d'« agir en ton nom » : c'est son texte standard pour toutes les apps. Je lis une fois ton profil public, puis je jette l'accès. Mon code est public, tu peux vérifier. N'entre jamais un code envoyé par quelqu'un d'autre. Valable 14 minutes.")
            await interaction.edit_original_response(embed=card(text), view=buttons((tr(interaction, "Open GitHub", "Ouvrir GitHub"), "https://github.com/login/device"), (tr(interaction, "What I do with it", "Ce que j'en fais"), SOURCE + "#your-github-account")))
            try: account = await self.gh.device_wait(start)
            except (GitHubError, OSError, asyncio.TimeoutError): account = None
            member = self.bot.home.get_member(user.id) if self.bot.home else None
            if not account or not member:
                return await interaction.edit_original_response(embed=card(tr(interaction, "The code expired or was refused. Click the button again when you're ready.", "Le code a expiré ou a été refusé. Reclique sur le bouton quand tu veux."), color=AMBER), view=None)
            if account.get("type") != "User":
                return await interaction.edit_original_response(embed=card(tr(interaction, "This is not a personal account.", "Ce n'est pas un compte personnel."), color=RED), view=None)
            try: self.db.run("INSERT INTO people VALUES (?, ?, ?, ?, ?)", user.id, account["id"], account["login"], name, time.time())
            except sqlite3.IntegrityError:
                await self.bot.note(self.bot.home, "🚩", "GitHub account already used", f"{user.mention} tried to link [{account['login']}]({account['html_url']}), already linked to another member.", RED)
                return await interaction.edit_original_response(embed=card(tr(interaction, "This GitHub account is already linked to someone else here. Write to the team if that's a mistake.", "Ce compte GitHub est déjà relié à quelqu'un d'autre ici. Écris à l'équipe si c'est une erreur."), color=RED), view=None)
            if r := role(self.bot.home, "Verified"): await self.bot.give(member, r, "GitHub linked")
            days = age(account["created_at"])
            await self.bot.note(self.bot.home, "🪪", "GitHub linked", f"{user.mention} is **[{account['login']}]({account['html_url']})**\n**First name** {safe(name)}\n**About** {safe(about)}\n"
                                f"**GitHub account** {days} days old, {account['public_repos']} public repos, {account['followers']} followers" + ("\n⚠️ Very recent account" if days < 60 else ""), AMBER if days < 60 else MINT, thumbnail=account["avatar_url"])
            await interaction.edit_original_response(embed=card(tr(interaction, f"Done! You're **{account['login']}** on GitHub. {emoji(self.bot.home, 'pip_party')}\nNow pick something to work on.",
                                                                   f"C'est bon ! Tu es **{account['login']}** sur GitHub. {emoji(self.bot.home, 'pip_party')}\nMaintenant, choisis sur quoi travailler."), color=MINT),
                                                     view=buttons((tr(interaction, "Pick an issue", "Choisir une issue"), "pip:pick", GREEN)))
        finally: self.linking.discard(user.id)

    # ── 2. Choisir ──
    async def known(self, interaction):
        if not await self.ready(interaction): return None
        me = self.db.person(interaction.user.id)
        if not me:
            await tell(interaction, tr(interaction, "First, let's link your GitHub account. It takes a minute.", "D'abord, relions ton compte GitHub. Ça prend une minute."),
                       view=buttons((tr(interaction, "Link my GitHub", "Relier mon GitHub"), "pip:verify", GREEN)))
        return me

    async def free(self, repo):
        """Ce qui est libre : ni assigné, ni déjà demandé, ni bloqué, ni ouvert par un bot."""
        taken = {r["number"] for r in self.db.all("SELECT number FROM requests WHERE repo = ? AND status IN ('pending', 'comment', 'assigned')", repo)}
        items = [i for i in await self.gh.open_issues(repo) if not i["assignees"] and i["number"] not in taken and not i.get("locked")
                 and i["user"]["type"] != "Bot" and not {"blocked", "wontfix", "invalid", "duplicate", "needs info"} & {l["name"] for l in i["labels"]}]
        first = lambda i: ("pull_request" in i, "good first issue" not in [l["name"] for l in i["labels"]], "help wanted" not in [l["name"] for l in i["labels"]], -i["number"])
        return sorted(items, key=first)

    async def show(self, interaction, embed, view):
        """Remplace le menu en cours quand on vient d'un menu, sinon en ouvre un."""
        if interaction.message and interaction.message.flags.ephemeral: await interaction.edit_original_response(embed=embed, view=view)
        else: await interaction.followup.send(embed=embed, view=view, ephemeral=True)

    async def wait(self, interaction):
        if interaction.type == discord.InteractionType.component and interaction.message.flags.ephemeral: await interaction.response.defer()
        else: await interaction.response.defer(ephemeral=True, thinking=True)

    async def pick_repo(self, interaction):
        if not await self.known(interaction): return
        await self.wait(interaction)
        counts = await asyncio.gather(*(self.free(r) for r in REPOS), return_exceptions=True)
        lost = [c for c in counts if isinstance(c, Exception)]
        if len(lost) == len(REPOS): raise lost[0]
        for e in lost: log.warning("pick: %s", e)
        choices = [(r, c) for r, c in zip(REPOS, counts) if c and c not in lost]
        if not choices:
            return await self.show(interaction, card(tr(interaction, f"Nothing to pick up right now. Take the **New issues** role to be told first, or suggest something in {link('ideas', self.bot.home)}.",
                                                        f"Rien à prendre pour l'instant. Prends le rôle **New issues** pour être prévenu, ou propose une idée dans {link('ideas', self.bot.home)}.")), buttons((tr(interaction, "My roles", "Mes rôles"), "pip:roles")))
        menu = discord.ui.Select(custom_id="pip:repo", placeholder=tr(interaction, "Which project?", "Quel projet ?"),
                                 options=[discord.SelectOption(label=r, value=r, description=f"{len(c)} " + tr(interaction, "free", "libre" + "s" * (len(c) > 1))) for r, c in choices])
        view = discord.ui.View(timeout=None); view.add_item(menu)
        await self.show(interaction, card(tr(interaction, "Where would you like to help?", "Où aimerais-tu aider ?")), view)

    async def pick_issue(self, interaction, repo=None, page="0"):
        repo = repo or interaction.data["values"][0]; page = int(page)
        if repo not in REPOS or not await self.known(interaction): return
        await self.wait(interaction)
        items = await self.free(repo); size = 25; pages = max(1, -(-len(items) // size)); page = min(page, pages - 1)
        if not items: return await self.show(interaction, card(tr(interaction, "Everything was just taken here.", "Tout vient d'être pris ici.")), buttons((tr(interaction, "Another project", "Un autre projet"), "pip:pick")))
        options = []
        for i in items[page * size:(page + 1) * size]:
            labels = [l["name"] for l in i["labels"]]
            options.append(discord.SelectOption(label=cut(f"#{i['number']} {i['title']}", 100), value=str(i["number"]), emoji="🔀" if "pull_request" in i else "🌱" if "good first issue" in labels else "📌",
                                                description=cut(("Pull request · " if "pull_request" in i else "") + ", ".join(labels), 100) or None))
        view = discord.ui.View(timeout=None)
        view.add_item(discord.ui.Select(custom_id=f"pip:issue:{repo}", placeholder=tr(interaction, "Which one?", "Laquelle ?"), options=options))
        if page: view.add_item(discord.ui.Button(label="◀", custom_id=f"pip:repo:{repo}:{page - 1}"))
        if page < pages - 1: view.add_item(discord.ui.Button(label="▶", custom_id=f"pip:repo:{repo}:{page + 1}"))
        view.add_item(discord.ui.Button(label=tr(interaction, "Another project", "Un autre projet"), custom_id="pip:pick"))
        await self.show(interaction, card(f"**{repo}**\n🌱 " + tr(interaction, "good first issue · 📌 issue · 🔀 pull request to help with", "bien pour commencer · 📌 issue · 🔀 pull request à aider")), view)

    async def show_issue(self, interaction, repo):
        if repo not in REPOS: return
        await self.wait(interaction)
        i = await self.gh.issue(repo, int(interaction.data["values"][0]))
        body = (i.get("body") or "").split("\n---")[0].strip()
        embed = card(cut(body, 1500) or "*…*", title=cut(f"#{i['number']} {i['title']}", 250), url=i["html_url"]).set_footer(text=f"{repo} · " + (", ".join(l["name"] for l in i["labels"]) or "issue"))
        await self.show(interaction, embed, buttons((tr(interaction, "I want this one", "Je veux celle-là"), f"pip:ask:{repo}:{i['number']}", GREEN),
                                                    (tr(interaction, "Back", "Retour"), f"pip:repo:{repo}:0"), ("GitHub", i["html_url"])))

    async def ask(self, interaction, repo, number):
        if repo not in REPOS or not await self.known(interaction): return
        if len(self.db.active(interaction.user.id)) >= MAX_ISSUES:
            return await tell(interaction, tr(interaction, f"You already have {MAX_ISSUES} in progress. Finish or release one first.", f"Tu en as déjà {MAX_ISSUES} en cours. Termines-en une ou rends-la d'abord."), color=AMBER,
                              view=buttons((tr(interaction, "My issues", "Mes issues"), "pip:mine")))
        # Le formulaire doit s'ouvrir en moins de 3 secondes : on lit la liste déjà en mémoire, la vérification vient après.
        item = next((i for i in (self.gh.cache.get(repo) or (0, []))[1] if i["number"] == int(number)), {"number": int(number)})
        await interaction.response.send_modal(PlanForm(self, repo, item, str(interaction.locale).startswith("fr")))

    # ── 3. Demander ──
    async def send_request(self, interaction, repo, item, plan):
        await interaction.response.defer(ephemeral=True, thinking=True)
        guild, me = self.bot.home, self.db.person(interaction.user.id)
        i = await self.gh.issue(repo, item["number"])
        if not me or i["state"] != "open" or i["assignees"] or len(self.db.active(interaction.user.id)) >= MAX_ISSUES:
            return await tell(interaction, tr(interaction, "Too late, this one isn't free anymore.", "Trop tard, elle n'est plus libre."), color=AMBER, view=buttons((tr(interaction, "Pick another", "En choisir une autre"), "pip:pick")))
        now, kind = time.time(), "pr" if "pull_request" in i else "issue"
        try: rid = self.db.run("INSERT INTO requests (discord_id, repo, number, kind, title, plan, status, created, updated) VALUES (?, ?, ?, ?, ?, ?, 'pending', ?, ?)",
                               interaction.user.id, repo, i["number"], kind, i["title"], plan, now, now).lastrowid
        except sqlite3.IntegrityError: return await tell(interaction, tr(interaction, "You already asked for this one.", "Tu l'as déjà demandée."), color=AMBER)
        desk = channel(guild, "requests")
        if not desk:
            self.db.move(rid, "pending", "cancelled"); return await tell(interaction, "The team's channel is missing, please tell a maintainer.", color=RED)
        others = self.db.all("SELECT status FROM requests WHERE discord_id = ? AND id != ?", interaction.user.id, rid)
        embed = card(f"**{ref(self.db.request(rid))}** {safe(i['title'])}\n\n>>> {safe(plan)}", title=f"{me['first_name']} wants to work on this", color=AMBER)
        embed.add_field(name="Who", value=f"{interaction.user.mention}\n[{me['login']}](https://github.com/{me['login']})")
        embed.add_field(name="Here since", value=discord.utils.format_dt(getattr(guild.get_member(interaction.user.id), "joined_at", None) or discord.utils.utcnow(), "R"))
        embed.add_field(name="Done so far", value=str(sum(o["status"] == "done" for o in others)))
        embed.set_thumbnail(url=interaction.user.display_avatar.url)
        lead = role(guild, "Maintainer")
        try: sent = await desk.send(lead.mention if lead else None, embed=embed, allowed_mentions=discord.AllowedMentions(roles=True),
                                    view=buttons(("Assign", f"pip:ok:{rid}", GREEN), ("Refuse", f"pip:no:{rid}", DANGER), ("GitHub", i["html_url"])))
        except discord.HTTPException: self.db.move(rid, "pending", "cancelled"); raise  # l'équipe n'a rien vu : la personne doit pouvoir redemander
        self.db.run("UPDATE requests SET message_id = ? WHERE id = ?", sent.id, rid)
        done = tr(interaction, f"Sent! A maintainer will read it, and I'll message you.", "C'est envoyé ! Un mainteneur va la lire, et je t'écris dès que j'ai la réponse.")
        comment = not await self.commented(repo, i["number"], me["login"])
        if comment: done += tr(interaction, "\n\n**Meanwhile, leave a comment on the issue.** GitHub only lets me assign people who wrote there.", "\n\n**En attendant, laisse un commentaire sur l'issue.** GitHub me laisse assigner seulement les gens qui y ont écrit.")
        await tell(interaction, done, color=MINT, view=buttons((tr(interaction, "Comment on GitHub", "Commenter sur GitHub") if comment else "GitHub", i["html_url"] + "#new_comment_field"), (tr(interaction, "My issues", "Mes issues"), "pip:mine")))

    async def commented(self, repo, number, login):
        try: await self.gh("GET", f"/repos/{ORG}/{repo}/issues/{number}/assignees/{login}"); return True
        except GitHubError: return False

    # ── 4. Décider (mainteneurs) ──
    async def approve(self, interaction, rid):
        if not is_maintainer(interaction.user): return await tell(interaction, "Only maintainers can do that.", color=RED)
        await interaction.response.defer()
        if not self.db.move(int(rid), "pending", "comment", interaction.user.id): return await tell(interaction, "Already handled.", color=AMBER)
        r = self.db.request(int(rid)); member = self.bot.home.get_member(r["discord_id"])
        if not member:
            self.db.move(r["id"], "comment", "cancelled"); return await self.close_card(self.bot.home, r["id"], "This person left the server", GREY)
        if c := role(self.bot.home, "Contributor"): await self.bot.give(member, c, "Request accepted")
        if not await self.try_assign(self.bot.home, r):
            await self.close_card(self.bot.home, r["id"], f"Accepted by {interaction.user.display_name}, waiting for a comment on GitHub", AMBER)
            ok = await dm(member, embed=card(f"**Accepted!** {ref(r)} is yours as soon as you leave a comment on it: GitHub only lets me assign people who wrote there. I'm watching, you have {COMMENT_DAYS} days.\n\n*Accepté ! Laisse un commentaire sur l'issue, et je te l'assigne tout de suite après.*", color=MINT), view=buttons(("Comment on GitHub", url(r) + "#new_comment_field")))
            if not ok: await self.bot.note(self.bot.home, "✉️", "Private messages closed", f"{member.mention} was accepted on {ref(r)} but can't receive my messages. They need to comment on the issue.", AMBER)

    async def try_assign(self, guild, r):
        """Assigne sur GitHub si possible. Vrai quand c'est fait."""
        me = self.db.person(r["discord_id"])
        if not me: self.db.move(r["id"], "comment", "cancelled"); return False
        try: done = await self.gh.assign(r["repo"], r["number"], me["login"])
        except (GitHubError, OSError, asyncio.TimeoutError) as e: log.warning("assign %s: %s", r["id"], e); return False
        if not done or not self.db.move(r["id"], "comment", "assigned"): return False
        await self.close_card(guild, r["id"], f"Assigned to {me['login']}", MINT)
        member = guild.get_member(r["discord_id"])
        if member:
            await dm(member, embed=card(f"{ref(r)} **is yours!** {safe(r['title'])}\n\nPut `Closes #{r['number']}` in the description of your pull request. Stuck? Ask in {link('dev', guild)}, nobody bites.\n\n*C'est à toi ! Une question ? Demande dans {link('dev', guild)}.*", color=MINT),
                     view=buttons(("Open on GitHub", url(r)), ("The guide", GUIDE)))
        await self.bot.note(guild, "🛠️", "Assigned", f"<@{r['discord_id']}> → {ref(r)}", MINT)
        return True

    async def refuse_form(self, interaction, rid):
        if not is_maintainer(interaction.user): return await tell(interaction, "Only maintainers can do that.", color=RED)
        await interaction.response.send_modal(RefuseForm(self, int(rid)))

    async def refuse(self, interaction, rid, reason):
        await interaction.response.defer()
        if not self.db.move(rid, "pending", "refused", interaction.user.id): return await tell(interaction, "Already handled.", color=AMBER)
        r = self.db.request(rid)
        await self.close_card(self.bot.home, rid, f"Refused by {interaction.user.display_name}", RED)
        if member := self.bot.home.get_member(r["discord_id"]):
            why = f"\n\n>>> {safe(reason)}" if reason else ""
            await dm(member, embed=card(f"Not this time for {ref(r)}.{why}" + ("" if reason else " Don't take it personally: pick another one, or ask the team.")), view=None)

    async def close_card(self, guild, rid, text, color):
        r, desk = self.db.request(rid), channel(guild, "requests")
        if not desk or not r["message_id"]: return
        try:
            message = await desk.fetch_message(r["message_id"]); embed = message.embeds[0]
            embed.color = color; embed.set_footer(text=text)
            await message.edit(content=None, embed=embed, view=buttons(("GitHub", url(r))))
        except (discord.HTTPException, IndexError): pass

    # ── 5. Suivre ──
    async def mine(self, interaction):
        rows = self.db.active(interaction.user.id)
        if not rows: return await tell(interaction, tr(interaction, "Nothing in progress.", "Rien en cours."), view=buttons((tr(interaction, "Pick an issue", "Choisir une issue"), "pip:pick", GREEN)))
        says = {"pending": tr(interaction, "waiting for a maintainer", "attend un mainteneur"), "comment": tr(interaction, "accepted, **leave a comment on it**", "acceptée, **laisse un commentaire dessus**"), "assigned": tr(interaction, "yours", "à toi")}
        view = buttons(*((cut(tr(interaction, "Release", "Rendre") + f" {r['repo']} #{r['number']}", 80), f"pip:drop:{r['id']}", DANGER) for r in rows),
                       *([(tr(interaction, "I commented", "J'ai commenté"), "pip:check", GREEN)] if any(r["status"] == "comment" for r in rows) else []))
        await tell(interaction, "\n".join(f"• {ref(r)} {safe(cut(r['title'], 90))}: {says[r['status']]}" for r in rows), title=tr(interaction, "In progress", "En cours"), view=view)

    async def check_comment(self, interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        rows = [r for r in self.db.active(interaction.user.id) if r["status"] == "comment"]
        done = [await self.try_assign(self.bot.home, r) for r in rows]
        await tell(interaction, tr(interaction, "It's yours!", "C'est à toi !") if any(done) else tr(interaction, "I don't see your comment yet. Give GitHub a minute.", "Je ne vois pas encore ton commentaire. Laisse une minute à GitHub."), color=MINT if any(done) else AMBER)

    async def drop(self, interaction, rid):
        r = self.db.request(int(rid))
        if not r or r["discord_id"] != interaction.user.id: return
        await interaction.response.defer(ephemeral=True, thinking=True)
        if await self.release(self.bot.home, r, f"Released by {interaction.user.display_name}"):
            await tell(interaction, tr(interaction, f"{ref(r)} is free again. No hard feelings!", f"{ref(r)} est de nouveau libre. Sans rancune !"))
        else: await tell(interaction, tr(interaction, "Already handled.", "Déjà fait."), color=AMBER)

    async def release(self, guild, r, why):
        if r["status"] not in ("pending", "comment", "assigned") or not self.db.move(r["id"], r["status"], "cancelled"): return False
        me = self.db.person(r["discord_id"])
        if r["status"] == "assigned" and me and self.gh.ready:
            try: await self.gh.unassign(r["repo"], r["number"], me["login"])
            except (GitHubError, OSError, asyncio.TimeoutError) as e: log.warning("unassign %s: %s", r["id"], e)
        await self.close_card(guild, r["id"], why, GREY)
        await self.bot.note(guild, "↩️", "Released", f"<@{r['discord_id']}> → {ref(r)}\n{why}", GREY)
        return True

    @tasks.loop(minutes=1)
    async def follow(self):
        """Assigne dès que le commentaire arrive, et prend des nouvelles au bout de deux semaines."""
        guild = self.bot.home
        if not guild or not self.gh.ready: return
        now = time.time()
        for r in self.db.all("SELECT * FROM requests WHERE status = 'comment'"):
            try:
                if now - r["updated"] > COMMENT_DAYS * 86400: await self.release(guild, r, f"No comment on GitHub after {COMMENT_DAYS} days")
                else: await self.try_assign(guild, r)
            except Exception: log.exception("follow %s", r["id"])  # imprévu : on réessaie au prochain tour
        for r in self.db.all("SELECT * FROM requests WHERE status = 'assigned' AND nudged = 0 AND updated < ?", now - NUDGE_DAYS * 86400):
            self.db.run("UPDATE requests SET nudged = 1 WHERE id = ?", r["id"])
            if member := guild.get_member(r["discord_id"]):
                await dm(member, embed=card(f"How is {ref(r)} going? Take your time. If you're stuck, ask in {link('dev', guild)}. If you've moved on, just release it.\n\n*Comment ça avance ? Si tu es bloqué·e, demande de l'aide. Si tu es passé à autre chose, rends-la.*"), view=buttons(("Release it", f"pip:drop:{r['id']}", DANGER), ("GitHub", url(r))))

    @follow.before_loop
    async def before(self): await self.bot.wait_until_ready()
    @follow.error
    async def failed(self, error): log.exception("follow", exc_info=error); await asyncio.sleep(60); self.follow.restart()

    async def forget(self, guild, discord_id, why):
        for r in self.db.active(discord_id): await self.release(guild, r, why)
        self.db.run("DELETE FROM requests WHERE discord_id = ?", discord_id)
        self.db.run("DELETE FROM people WHERE discord_id = ?", discord_id)

    @commands.Cog.listener()
    async def on_member_remove(self, member):
        if member.guild == self.bot.home: await self.forget(member.guild, member.id, "This person left the server")

    @commands.Cog.listener()
    async def on_ready(self):
        """Ceux qui sont partis pendant que Pip était éteint : on oublie aussi leur compte."""
        guild = self.bot.get_guild(self.bot.home_id)
        for p in self.db.all("SELECT discord_id FROM people") if guild else []:
            if guild.get_member(p["discord_id"]): continue
            try: await guild.fetch_member(p["discord_id"])
            except discord.NotFound: await self.forget(guild, p["discord_id"], "This person left the server")
            except discord.HTTPException as e: log.warning("left? %s", e)

    # ── Commandes ──
    @app_commands.command(description="Link your GitHub account")
    async def verify(self, interaction): await self.start_link(interaction)
    @app_commands.command(description="Pick an issue or a pull request to work on")
    async def contribute(self, interaction): await self.pick_repo(interaction)
    @app_commands.command(description="What you are working on")
    async def mywork(self, interaction): await self.mine(interaction)
    @app_commands.command(description="Forget my GitHub account and release my issues")
    async def unlink(self, interaction):
        if not self.db.person(interaction.user.id): return await tell(interaction, tr(interaction, "No GitHub account linked.", "Aucun compte GitHub relié."))
        await interaction.response.defer(ephemeral=True, thinking=True)
        await self.forget(self.bot.home, interaction.user.id, "GitHub account unlinked")
        if r := role(self.bot.home, "Verified"): await self.bot.take(interaction.user, r, "GitHub unlinked")
        await tell(interaction, tr(interaction, "Done, I forgot your GitHub account and your requests. You can also remove me [on GitHub](https://github.com/settings/apps/authorizations).", "C'est fait, j'ai oublié ton compte GitHub et tes demandes. Tu peux aussi me retirer [sur GitHub](https://github.com/settings/apps/authorizations)."))
    @app_commands.command(description="Who is this person on GitHub?")
    async def whois(self, interaction, member: discord.Member):
        p = self.db.person(member.id)
        if not p: return await tell(interaction, tr(interaction, f"{member.mention} hasn't linked a GitHub account.", f"{member.mention} n'a pas relié de compte GitHub."))
        rows = self.db.all("SELECT * FROM requests WHERE discord_id = ?", member.id)
        name = f"**First name** {safe(p['first_name'])}\n" if is_staff(interaction.user) else ""
        await tell(interaction, f"{member.mention} is **[{p['login']}](https://github.com/{p['login']})**\n{name}**Finished** {sum(r['status'] == 'done' for r in rows)}\n**In progress** " + (", ".join(ref(r) for r in rows if r["status"] == "assigned") or "nothing"))

async def setup(bot): await bot.add_cog(Contribute(bot))
