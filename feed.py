"""Ce qui se passe sur GitHub : commits, issues, pull requests, commentaires, étoiles, versions, et bravo à ceux qui finissent."""
import asyncio, datetime as dt, logging, re
import discord
from discord.ext import commands, tasks
from common import *
from github import GitHubError

log = logging.getLogger("pip.feed")
stamp = lambda when: when.strftime("%Y-%m-%dT%H:%M:%SZ")
IMAGE = re.compile(r"!\[[^\]\n]*\]\(\s*<?(https://[^\s)>]+)>?[^)\n]*\)|<img\b[^>]*?\bsrc=[\"'](https://[^\"']+)[\"'][^>]*>", re.I)
COMMITS = 10  # au-delà, on compte

def notes(body):
    """Les notes d'une version, sans leurs images : Discord n'en montre qu'une, à part. Rend le texte et la première image."""
    body = re.sub(r"<!--.*?-->", "", body or "", flags=re.S); found = IMAGE.search(body)
    return re.sub(r"\n{3,}", "\n\n", IMAGE.sub("", body)).strip(), found and (found[1] or found[2])

class Feed(commands.Cog):
    def __init__(self, bot): self.bot, self.db, self.gh = bot, bot.store, bot.github
    async def cog_load(self): self.poll.start()
    async def cog_unload(self): self.poll.cancel()

    @tasks.loop(minutes=2)
    async def poll(self):
        if not self.gh.ready or not self.bot.home: return
        for repo in REPOS:
            try: await self.look(repo)
            except (GitHubError, OSError, asyncio.TimeoutError, discord.HTTPException) as e: log.warning("%s: %s", repo, e)
            for part in (self.pushes, self.comments, self.fans):
                try: await part(repo)
                except (GitHubError, OSError, asyncio.TimeoutError, discord.HTTPException) as e: log.warning("%s, %s: %s", repo, part.__name__, e)
    @poll.before_loop
    async def before(self): await self.bot.wait_until_ready()
    @poll.error
    async def failed(self, error): log.exception("poll", exc_info=error); self.poll.restart()

    async def look(self, repo):
        key, now = f"since:{repo}", dt.datetime.now(dt.timezone.utc)
        since = self.db.get(key)
        if not since: return self.db.set(key, stamp(now))  # premier passage : on ne raconte pas le passé
        # Une minute de marge : GitHub indexe parfois en retard. « first » évite de raconter deux fois.
        since = stamp(dt.datetime.fromisoformat(since) - dt.timedelta(minutes=1))
        items = await self.gh("GET", f"/repos/{ORG}/{repo}/issues", params={"state": "all", "sort": "updated", "direction": "asc", "per_page": "100", "since": since})
        for i in items:
            pr, bot = "pull_request" in i, i["user"]["type"] == "Bot"
            if i["created_at"] >= since and not bot and self.first(f"new:{repo}:{i['number']}"): await self.opened(repo, i, pr)
            labels = {l["name"] for l in i["labels"]}
            if not pr and i["state"] == "open" and not i["assignees"] and labels & {"good first issue", "help wanted"} and self.first(f"ping:{repo}:{i['number']}"): await self.ping(repo, i)
            if i["state"] == "closed" and (i["closed_at"] or "") >= since and self.first(f"closed:{repo}:{i['number']}:{i['closed_at']}"): await self.closed(repo, i, pr, bot)
        for r in await self.gh("GET", f"/repos/{ORG}/{repo}/releases", params={"per_page": "5"}):
            if not r["draft"] and (r["published_at"] or "") >= since and self.first(f"release:{r['id']}"): await self.released(repo, r)
        self.db.set(key, stamp(now))

    def first(self, key):
        if self.db.get(key): return False
        self.db.set(key, 1); return True

    async def post(self, where, embed, ping=None, view=None):
        hall = channel(self.bot.home, where); r = role(self.bot.home, ping) if ping else None
        if not hall: return
        try: return await hall.send(r.mention if r else None, embed=embed, allowed_mentions=discord.AllowedMentions(roles=[r] if r else False), **({"view": view} if view else {}))
        except discord.HTTPException as e: log.warning("%s: %s", where, e)  # une nouvelle perdue, mais la suite (demandes finies, rôles) se fait

    def about(self, repo, i, what, color):
        return card(title=cut(f"{what} · {i['title']}", 250), url=i["html_url"], color=color).set_author(name=i["user"]["login"], url=i["user"]["html_url"], icon_url=i["user"]["avatar_url"]).set_footer(text=f"{repo} #{i['number']}")

    # Comme le webhook de GitHub, en allant voir : rien à ouvrir sur Internet. Au premier passage, on retient sans raconter.
    def by(self, embed, user):
        return embed.set_author(name=user["login"], url=user["html_url"], icon_url=user["avatar_url"]) if user else embed

    async def pushes(self, repo):
        key = f"head:{repo}"; old = self.db.get(key)
        head = (await self.gh("GET", f"/repos/{ORG}/{repo}/commits", params={"per_page": "1"}))[0]
        if head["sha"] == old: return
        if old:
            try: got = await self.gh("GET", f"/repos/{ORG}/{repo}/compare/{old}...{head['sha']}")
            except GitHubError as e:
                if e.status != 404: raise
                got = None  # l'historique a été réécrit, l'ancien commit n'existe plus
            rewritten = not got or got["status"] != "ahead"; new = got["commits"] if got else [head]; total = got["total_commits"] if got else 1
            if rewritten and not new: new, total = [head], 1
            who = lambda c: (c.get("author") or {}).get("login") or c["commit"]["author"]["name"]
            lines = [f"[`{c['sha'][:7]}`]({c['html_url']}) {safe(cut(c['commit']['message'].splitlines()[0] if c['commit']['message'] else '…', 90))} · {safe(who(c))}" for c in new[-COMMITS:]]
            if total > len(lines): lines.insert(0, f"*{total - len(lines)} more before these*")
            title = f"[{repo}] History rewritten" if rewritten else f"[{repo}] {total} new commit{'s' * (total > 1)}"
            await self.post("github", self.by(card("\n".join(lines), title=title, url=got["html_url"] if got else head["html_url"], color=RED if rewritten else CORAL), head.get("author")))
        self.db.set(key, head["sha"])

    async def comments(self, repo):
        key, now = f"comments:{repo}", stamp(dt.datetime.now(dt.timezone.utc)); since = self.db.get(key)
        if since:
            margin = stamp(dt.datetime.fromisoformat(since) - dt.timedelta(minutes=1))
            for kind in ("issues", "pulls"):  # la discussion, puis les remarques sur le code
                for c in await self.gh("GET", f"/repos/{ORG}/{repo}/{kind}/comments", params={"since": margin, "sort": "updated", "direction": "asc", "per_page": "100"}):
                    user = c.get("user") or {}
                    if c["created_at"] < margin or user.get("type") == "Bot" or not self.first(f"comment:{c['id']}"): continue
                    number = (c.get("issue_url") or c.get("pull_request_url") or "").rsplit("/", 1)[-1]
                    await self.post("github", self.by(card(safe(cut((c["body"] or "").strip(), 400)), title=f"[{repo}] 💬 New comment on #{number}", url=c["html_url"], color=GREY), user))
        self.db.set(key, now)

    async def fans(self, repo):
        """Les étoiles et les copies. On retient qui : retirer puis remettre une étoile ne fait pas de bruit."""
        about = await self.gh("GET", f"/repos/{ORG}/{repo}")
        for what, count, title in (("stargazers", about["stargazers_count"], "⭐ New star"), ("forks", about["forks_count"], "🍴 New fork")):
            key = f"{what}:{repo}"; old = self.db.get(key)
            if old is not None and count > int(old):
                params = {"per_page": "100"} | ({"page": str((count + 99) // 100)} if what == "stargazers" else {"sort": "newest"})
                got = await self.gh("GET", f"/repos/{ORG}/{repo}/{what}", params=params); fresh = count - int(old)
                for x in (got[-fresh:] if what == "stargazers" else reversed(got[:fresh])):
                    user = x if what == "stargazers" else x["owner"]
                    if self.first(f"{what}:{repo}:{user['id']}"): await self.post("github", self.by(card(title=f"[{repo}] {title}", url=x["html_url"] if what == "forks" else about["html_url"], color=AMBER if what == "stargazers" else SKY).set_footer(text=f"{count} in total"), user))
            if str(count) != old: self.db.set(key, count)

    async def opened(self, repo, i, pr): await self.post("github", self.about(repo, i, "🔀 New pull request" if pr else "📌 New issue", SKY if pr else AMBER))
    async def ping(self, repo, i):
        embed = self.about(repo, i, "🌱 Up for grabs", MINT); embed.description = safe(cut((i.get("body") or "").split("\n---")[0].strip(), 400))
        await self.post("github", embed, "New issues", buttons(("I want this one", f"pip:ask:{repo}:{i['number']}", discord.ButtonStyle.success), ("GitHub", i["html_url"])))

    async def closed(self, repo, i, pr, bot):
        merged = pr and i["pull_request"].get("merged_at")
        if not bot and (merged or not pr): await self.post("github", self.about(repo, i, "🎉 Merged" if merged else "✅ Closed", VIOLET if merged else GREY))
        # Les demandes liées à cette issue sont finies. « Pas prévu » ne compte pas comme terminé.
        good = merged or (not pr and i.get("state_reason") == "completed"); who = set()
        for r in self.db.all("SELECT * FROM requests WHERE repo = ? AND number = ? AND status IN ('pending', 'comment', 'assigned')", repo, i["number"]):
            if self.db.move(r["id"], r["status"], "done" if good and r["status"] == "assigned" else "cancelled") and good and r["status"] == "assigned": who.add(r["discord_id"])
        if merged and (p := self.db.one("SELECT * FROM people WHERE github_id = ?", i["user"]["id"])): who.add(p["discord_id"])
        for uid in who:
            member = self.bot.home.get_member(uid)
            if not member: continue
            if c := role(self.bot.home, "Contributor"): await self.bot.give(member, c, "Contribution merged")
            if merged and self.first(f"bravo:{repo}:{i['number']}:{uid}"):
                await self.post("general", card(f"{emoji(self.bot.home, 'pip_party')} {member.mention} just got a change into **{repo}**: [{safe(i['title'])}]({i['html_url']}). Thank you!", color=MINT))

    async def released(self, repo, r):
        text, image = notes(r["body"]); name = r["name"] or r["tag_name"]
        # Le titre des notes dit souvent déjà le nom de la version.
        text = re.sub(rf"\A#+ *{re.escape(name)} *(?:\n|\Z)", "", text).strip()
        embed = card(cut(text, 3000), title=cut(name if repo.lower() in name.lower().replace(" ", "-") else f"{repo} {name}", 250), url=r["html_url"])
        if image: embed.set_image(url=image)
        await self.post("announcements", embed, "Releases", buttons(("Download and notes", r["html_url"])))
        await self.post("github", self.by(card(title=cut(f"[{repo}] 🚀 New release: {name}", 250), url=r["html_url"], color=MINT), r.get("author")))

async def setup(bot): await bot.add_cog(Feed(bot))
