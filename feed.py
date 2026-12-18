"""Ce qui se passe sur GitHub : nouvelles issues, pull requests, versions, et bravo à ceux qui finissent."""
import asyncio, datetime as dt, logging
import discord
from discord.ext import commands, tasks
from common import *
from github import GitHubError

log = logging.getLogger("pip.feed")
stamp = lambda when: when.strftime("%Y-%m-%dT%H:%M:%SZ")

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
    @poll.before_loop
    async def before(self): await self.bot.wait_until_ready()
    @poll.error
    async def failed(self, error): log.exception("poll", exc_info=error); self.poll.restart()

    async def look(self, repo):
        key, now = f"since:{repo}", dt.datetime.now(dt.timezone.utc)
        since = self.db.get(key)
        if not since: return self.db.set(key, stamp(now))  # premier passage : on ne raconte pas le passé
        # Une minute de marge : GitHub indexe parfois en retard. « first » évite de raconter deux fois.
        items = await self.gh("GET", f"/repos/{ORG}/{repo}/issues", params={"state": "all", "sort": "updated", "direction": "asc", "per_page": "100", "since": stamp(dt.datetime.fromisoformat(since) - dt.timedelta(minutes=1))})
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
        if hall: return await hall.send(r.mention if r else None, embed=embed, allowed_mentions=discord.AllowedMentions(roles=[r] if r else False), **({"view": view} if view else {}))

    def about(self, repo, i, what, color):
        return card(title=cut(f"{what} · {i['title']}", 250), url=i["html_url"], color=color).set_author(name=i["user"]["login"], url=i["user"]["html_url"], icon_url=i["user"]["avatar_url"]).set_footer(text=f"{repo} #{i['number']}")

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
        await self.post("announcements", card(cut(r["body"] or "", 3000), title=cut(f"{repo} {r['name'] or r['tag_name']}", 250), url=r["html_url"]), "Releases", buttons(("Download and notes", r["html_url"])))

async def setup(bot): await bot.add_cog(Feed(bot))
