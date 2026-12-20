"""Les parcours importants, avec un faux Discord et un faux GitHub : python test_pip.py"""
import asyncio, os, shutil, sys, tempfile, types, unittest
from unittest.mock import AsyncMock, MagicMock
sys.dont_write_bytecode = True
TMP = tempfile.mkdtemp(); os.environ |= {"PIP_DATA": TMP, "DISCORD_GUILD_ID": "1"}
import discord, common, contribute, feed, main, moderation, welcome
from github import GitHub, GitHubError

def thing(cls, **k):
    m = MagicMock(spec=cls); m.configure_mock(**k); return m

def refusal(cls=discord.HTTPException, status=500, code=0): return cls(MagicMock(status=status, reason="no"), {"code": code, "message": "no"})

def a_role(name, pos, rid): r = MagicMock(spec=discord.Role, id=rid, managed=False, position=pos, mention=f"<@&{rid}>"); r.name = name; r.is_default.return_value = False; return r

class FakeGitHub:
    ready = True
    def __init__(self):
        self.cache, self.commented, self.assigned, self.issues, self.login_ok = {}, set(), {}, {}, True
        for n, extra in ((1, {}), (2, {"labels": [{"name": "good first issue"}]}), (3, {"pull_request": {}}), (4, {"assignees": [{"login": "x"}]}), (5, {"labels": [{"name": "blocked"}]}), (6, {"user": {"type": "Bot", "login": "b"}})):
            self.issues[n] = dict(number=n, title=f"Issue {n}", state="open", assignees=[], labels=[], body="Do it.\n---\nfooter", html_url=f"https://github.com/open-pokko/nest/issues/{n}", user={"type": "User", "login": "someone"}) | extra
    async def open_issues(self, repo): items = list(self.issues.values()) if repo == "nest" else []; self.cache[repo] = (0, items); return items
    async def issue(self, repo, n): return self.issues[n]
    async def assign(self, repo, n, login):
        if login not in self.commented: return False
        self.issues[n]["assignees"] = [{"login": login}]; self.assigned[n] = login; return True
    async def unassign(self, repo, n, login): self.assigned.pop(n, None); self.issues[n]["assignees"] = []
    async def device_start(self): return {"user_code": "ABCD-1234", "device_code": "x", "expires_in": 900}
    async def device_wait(self, start): return dict(id=42, login="alexdev", type="User", html_url="https://github.com/alexdev", created_at="2020-01-01T00:00:00Z", public_repos=3, followers=1, avatar_url="https://x/y.png") if self.login_ok else None
    async def __call__(self, *a, **k): raise GitHubError(404, "")

class Tests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.bot = bot = MagicMock(); bot.routes = {}; bot.store = common.Store(":memory:"); bot.github = self.gh = FakeGitHub()
        for n in ("note", "give", "take"): setattr(bot, n, AsyncMock())
        names = {"Maintainer": 9, "Moderator": 8, "Contributor": 5, "Verified": 4}
        self.roles = {n: a_role(n, p, p) for n, p in names.items()}
        self.desk = thing(discord.TextChannel, name="📥・requests"); self.desk.name = "📥・requests"; self.desk.send = AsyncMock(return_value=MagicMock(id=777)); self.desk.fetch_message = AsyncMock()
        self.hall = thing(discord.TextChannel); self.hall.name = "💬・general"; self.hall.send = AsyncMock()
        self.alex = self.person(10, "alex"); self.sam = self.person(11, "sam"); self.boss = self.person(1, "boss", [self.roles["Maintainer"]])
        people = {m.id: m for m in (self.alex, self.sam, self.boss)}
        self.guild = thing(discord.Guild, id=1, roles=list(self.roles.values()), channels=[self.desk, self.hall], emojis=[]); self.guild.get_member = people.get; bot.home = bot.get_guild.return_value = self.guild
        self.cog = contribute.Contribute(bot)

    def person(self, uid, name, roles=()):
        m = thing(discord.Member, id=uid, display_name=name, mention=f"<@{uid}>", roles=list(roles), bot=False, guild_permissions=discord.Permissions.none(), joined_at=discord.utils.utcnow()); m.name = name; m.send = AsyncMock(); return m

    def act(self, who, values=None):
        i = MagicMock(); i.user, i.guild, i.locale = who, self.guild, "en-US"; i.data = {"values": values or []}; i.type = discord.InteractionType.component
        i.message.flags.ephemeral = False; state = {"done": False}
        async def done(*a, **k): state["done"] = True
        i.response.is_done = lambda: state["done"]
        for n in ("defer", "send_message", "send_modal", "edit_message"): setattr(i.response, n, AsyncMock(side_effect=done))
        i.followup.send = AsyncMock(); i.edit_original_response = AsyncMock(); return i

    def said(self, i):
        calls = [*i.response.send_message.call_args_list, *i.followup.send.call_args_list, *i.edit_original_response.call_args_list]
        return " ".join(c.kwargs["embed"].description or "" for c in calls if c.kwargs.get("embed"))

    async def link(self, who, name="Alex"): i = self.act(who); await self.cog.link_github(i, name, "I like bots"); return i
    async def request(self, who, n): i = self.act(who); await self.cog.send_request(i, "nest", {"number": n}, "I would read the code and then change it."); return i

    async def test_whole_path(self):
        i = self.act(self.alex); await self.cog.pick_repo(i); self.assertIn("link your GitHub", self.said(i))
        i = await self.link(self.alex); self.assertIn("ABCD-1234", self.said(i)); self.assertIn("alexdev", self.said(i)); self.bot.give.assert_awaited_with(self.alex, self.roles["Verified"], "GitHub linked")
        self.assertEqual([x["number"] for x in await self.cog.free("nest")], [2, 1, 3])       # ni assignée, ni bloquée, ni d'un bot ; les faciles d'abord
        i = await self.request(self.alex, 2); self.assertIn("leave a comment", self.said(i)); self.desk.send.assert_awaited_once()
        self.assertNotIn(2, [x["number"] for x in await self.cog.free("nest")])
        rid = self.bot.store.active(10)[0]["id"]
        i = self.act(self.sam); await self.cog.approve(i, str(rid)); self.assertIn("Only maintainers", self.said(i)); self.assertEqual(self.bot.store.request(rid)["status"], "pending")
        await self.cog.approve(self.act(self.boss), str(rid)); self.assertEqual(self.bot.store.request(rid)["status"], "comment"); self.assertEqual(self.gh.assigned, {})
        i = self.act(self.boss); await self.cog.approve(i, str(rid)); self.assertIn("Already", self.said(i))
        self.gh.commented.add("alexdev"); await self.cog.follow.coro(self.cog)
        self.assertEqual((self.bot.store.request(rid)["status"], self.gh.assigned), ("assigned", {2: "alexdev"})); self.assertIn("is yours", self.alex.send.call_args.kwargs["embed"].description)
        i = self.act(self.sam); await self.cog.drop(i, str(rid)); self.assertEqual(self.gh.assigned, {2: "alexdev"})                # pas la sienne
        await self.cog.on_member_remove(types.SimpleNamespace(guild=self.guild, id=10)); self.assertEqual(self.gh.assigned, {}); self.assertIsNone(self.bot.store.person(10)); self.assertIsNone(self.bot.store.request(rid))

    async def test_one_github_per_person(self):
        await self.link(self.alex); i = await self.link(self.sam, "Sam"); self.assertIn("already linked to someone else", self.said(i)); self.assertIsNone(self.bot.store.person(11))
    async def test_refused_code(self):
        self.gh.login_ok = False; i = await self.link(self.alex); self.assertIn("expired", self.said(i)); self.assertIsNone(self.bot.store.person(10)); self.assertFalse(self.cog.linking)
    async def test_limits(self):
        await self.link(self.alex); await self.request(self.alex, 1); i = await self.request(self.alex, 1); self.assertIn("already", self.said(i).lower())
        await self.request(self.alex, 2); i = self.act(self.alex); await self.cog.ask(i, "nest", "3"); self.assertIn("already have 2", self.said(i))
        i = await self.request(self.alex, 4); self.assertIn("Too late", self.said(i)); self.assertEqual(len(self.bot.store.active(10)), 2)
    async def test_refuse(self):
        await self.link(self.alex); await self.request(self.alex, 1); await self.cog.refuse(self.act(self.boss), 1, "Not now"); self.assertEqual(self.bot.store.request(1)["status"], "refused"); self.assertIn("Not now", self.alex.send.call_args.kwargs["embed"].description)
    async def test_unknown_repo(self):
        await self.link(self.alex); i = self.act(self.alex); await self.cog.ask(i, "../../evil", "1"); i.response.send_modal.assert_not_awaited()

    async def test_feed(self):
        f = feed.Feed(self.bot); f.post = AsyncMock(); await self.link(self.alex); await self.request(self.alex, 1); self.bot.store.move(1, "pending", "comment"); self.bot.store.move(1, "comment", "assigned")
        issue = self.gh.issues[1] | dict(created_at="2026-01-01T00:00:00Z", state="closed", closed_at="2026-06-01T00:00:00Z", state_reason="completed")
        pr = self.gh.issues[3] | dict(created_at="2026-06-01T00:00:00Z", state="closed", closed_at="2026-06-01T00:00:00Z", pull_request={"merged_at": "2026-06-01T00:00:00Z"}, user={"type": "User", "login": "alexdev", "id": 42, "html_url": "https://x", "avatar_url": "https://x"})
        issue["user"] = pr["user"]
        class G:
            ready = True
            async def __call__(s, m, path, **k): return [dict(id=1, draft=False, published_at="2026-06-01T00:00:00Z", body="Notes", name="v1", tag_name="v1", html_url="https://x")] if "releases" in path else [issue, pr]
        f.gh = G(); await f.look("nest"); f.post.assert_not_awaited()                                  # premier passage : silence
        self.bot.store.set("since:nest", "2026-05-01T00:00:00Z"); await f.look("nest"); where = [c.args[0] for c in f.post.await_args_list]
        self.assertEqual(sorted(where), ["announcements", "general", "github", "github", "github", "github"]); self.assertEqual(self.bot.store.request(1)["status"], "done")
        self.bot.store.set("since:nest", "2026-05-01T00:00:00Z"); await f.look("nest"); self.assertEqual(f.post.await_count, 6)      # rien en double

    async def test_release_picture(self):
        text, image = feed.notes("# Title\n\n![The catalogue](https://x.y/a(1.png)\n\n\nHello [a link](https://z)\n<img width=3 src='https://x.y/b.png'>"); self.assertEqual(image, "https://x.y/a(1.png")
        self.assertNotIn("!", text); self.assertIn("[a link](https://z)", text); self.assertNotIn("<img", text); self.assertEqual(feed.notes(None), ("", None))
        f = feed.Feed(self.bot); f.post = AsyncMock()
        await f.released("open-pokko", dict(name="Open-Pokko 0.3.0: mini-apps", tag_name="v0.3.0", html_url="https://x", body="# Open-Pokko 0.3.0: mini-apps\n\nAsk a Pok.\n\n![The catalogue](https://x.y/a.png)\n"))
        embed = f.post.await_args_list[0].args[1]; self.assertEqual((embed.title, embed.description, embed.image.url), ("Open-Pokko 0.3.0: mini-apps", "Ask a Pok.", "https://x.y/a.png"))

    async def test_activity(self):
        person = dict(login="sam", id=7, type="User", html_url="https://github.com/sam", avatar_url="https://x/y.png"); commit = lambda n, text="fix: a *thing*\n\nmore": dict(sha=f"{n:040d}", html_url=f"https://c/{n}", author=person, commit=dict(message=text, author=dict(name="Sam")))
        world = dict(head=1, stars=3, forks=0, lost=False)
        class G:
            ready = True
            async def __call__(s, m, path, **k):
                if "/compare/" in path:
                    if world["lost"]: raise GitHubError(404, "")
                    old = int(path.split("/compare/")[1].split("...")[0]); new = [commit(n) for n in range(old + 1, world["head"] + 1)]; return dict(status="ahead", commits=new, total_commits=len(new), html_url="https://compare")
                if path.endswith("/commits"): return [commit(world["head"])]
                if path.endswith("/issues/comments"): return [dict(id=1, created_at="2026-06-01T00:00:00Z", user=person, body="Hello @everyone", html_url="https://c", issue_url="https://api/issues/12"), dict(id=2, created_at="2026-06-01T00:00:00Z", user=person | {"type": "Bot"}, body="beep", html_url="https://c", issue_url="https://api/issues/12"), dict(id=3, created_at="2020-06-01T00:00:00Z", user=person, body="old", html_url="https://c", issue_url="https://api/issues/12")]
                if path.endswith("/pulls/comments"): return []
                if path.endswith("/stargazers"): return [person | {"id": n, "login": f"fan{n}"} for n in range(world["stars"])]
                if path.endswith("/forks"): return [dict(owner=person, html_url="https://fork")]
                return dict(stargazers_count=world["stars"], forks_count=world["forks"], html_url="https://repo")
        f = feed.Feed(self.bot); f.gh = G(); f.post = AsyncMock(); titles = lambda: [c.args[1].title for c in f.post.await_args_list]
        async def round():
            f.post.reset_mock()
            for part in (f.pushes, f.comments, f.fans): await part("nest")
        await round(); self.assertEqual(titles(), [])                                                    # premier passage : silence
        self.bot.store.set("comments:nest", "2026-05-01T00:00:00Z"); world |= dict(head=14, stars=5, forks=1); await round()
        self.assertEqual(titles(), ["[nest] 13 new commits", "[nest] 💬 New comment on #12", "[nest] ⭐ New star", "[nest] ⭐ New star", "[nest] 🍴 New fork"])
        text = f.post.await_args_list[0].args[1].description; self.assertIn("3 more", text); self.assertEqual(text.count("https://c/"), 10); self.assertNotIn("more\n\n", text); self.assertIn("\\*thing\\*", text)
        self.assertNotIn("@everyone", f.post.await_args_list[1].args[1].description)
        await round(); self.assertEqual(titles(), [])                                                    # rien en double
        world["stars"] = 4; await round(); world["stars"] = 5; await round(); self.assertEqual(titles(), [])   # une étoile retirée puis remise
        world |= dict(head=20, lost=True); await round(); self.assertEqual(titles(), ["[nest] History rewritten"])

    async def test_closed_private_messages(self):
        """Quelqu'un qui n'accepte pas les messages privés peut quand même être sanctionné."""
        m = moderation.Moderation(self.bot); self.sam.create_dm = AsyncMock(); self.sam.mutual_guilds = [self.guild]; self.sam.send.side_effect = refusal(discord.Forbidden, 403, 50007)
        i, act = self.act(self.boss), AsyncMock(); await m.punish(i, self.sam, "banned", "🔨", "spam", act); act.assert_awaited_once(); self.assertIn("weren't told", self.said(i))

    async def test_request_from_a_private_message(self):
        """Le message d'accueil mène aux issues : là, Discord donne un User, sans date d'arrivée."""
        await self.link(self.alex); user = thing(discord.User, id=10, display_name="alex", mention="<@10>"); user.name = "alex"
        i = await self.request(user, 1); self.assertIn("Sent!", self.said(i)); self.desk.send.assert_awaited_once()

    async def test_request_that_never_reached_the_team(self):
        await self.link(self.alex); self.desk.send.side_effect = refusal()
        with self.assertRaises(discord.HTTPException): await self.request(self.alex, 1)
        self.assertEqual(self.bot.store.active(10), []); self.desk.send.side_effect = None
        i = await self.request(self.alex, 1); self.assertIn("Sent!", self.said(i))

    async def test_lock_refused_by_discord(self):
        m = moderation.Moderation(self.bot); self.hall.id = 5; self.hall.overwrites_for.return_value = discord.PermissionOverwrite(); self.hall.set_permissions = AsyncMock(side_effect=refusal(discord.Forbidden, 403))
        async def door(closed): i = self.act(self.boss); i.channel = self.hall; await m.door(i, closed); return self.said(i)
        with self.assertRaises(discord.Forbidden): await door(True)
        self.hall.set_permissions.side_effect = None; self.assertIn("closed for now", await door(True)); self.assertIn("Already", await door(True)); self.assertIn("Open again", await door(False))

    async def test_report_is_sent_again_if_the_team_missed_it(self):
        m = moderation.Moderation(self.bot); log = thing(discord.TextChannel); log.name = "mod-log"; log.send = AsyncMock(side_effect=refusal()); self.guild.channels.append(log)
        bad = MagicMock(id=9, content="rude", attachments=[], created_at=discord.utils.utcnow(), jump_url="https://discord.com/x"); bad.author.mention, bad.channel.mention = "<@5>", "<#6>"
        with self.assertRaises(discord.HTTPException): await m.report(self.act(self.alex), bad)
        log.send.side_effect = None; log.send.reset_mock(); await m.report(self.act(self.alex), bad); await m.report(self.act(self.sam), bad); log.send.assert_awaited_once()

    async def test_a_form_that_fails_says_so(self):
        """Discord n'appelle pas main.oops pour un formulaire : sans réponse, la personne voit « réfléchit… » un quart d'heure."""
        for form in (contribute.NameForm(self.cog, False), contribute.PlanForm(self.cog, "nest", {"number": 1}, False), contribute.RefuseForm(self.cog, 1), moderation.Announce(None, "nobody", None)):
            i, error = self.act(self.alex), GitHubError(502, ""); i.client.oops = AsyncMock(); await form.on_error(i, error); i.client.oops.assert_awaited_once_with(i, error)

    async def test_one_repository_in_error(self):
        await self.link(self.alex); works = self.gh.open_issues
        async def some(repo):
            if repo == "website": raise GitHubError(502, "")
            return await works(repo)
        self.gh.open_issues = some; i = self.act(self.alex); await self.cog.pick_repo(i); self.assertIn("Where would you like", self.said(i))
        async def none(repo): raise GitHubError(502, "")
        self.gh.open_issues = none
        with self.assertRaises(GitHubError): await self.cog.pick_repo(self.act(self.alex))

    async def test_discord_fails_while_an_issue_closes(self):
        f = feed.Feed(self.bot); await self.link(self.alex); await self.request(self.alex, 1); self.bot.store.move(1, "pending", "comment"); self.bot.store.move(1, "comment", "assigned")
        news = thing(discord.TextChannel); news.name = "github"; news.send = AsyncMock(side_effect=refusal()); self.guild.channels.append(news)
        issue = self.gh.issues[1] | dict(created_at="2026-01-01T00:00:00Z", state="closed", closed_at="2026-06-01T00:00:00Z", state_reason="completed", user={"type": "User", "login": "x", "id": 3, "html_url": "https://x", "avatar_url": "https://x"})
        f.gh = AsyncMock(side_effect=lambda m, path, **k: [] if "releases" in path else [issue])
        self.bot.store.set("since:nest", "2026-05-01T00:00:00Z"); await f.look("nest"); self.assertEqual(self.bot.store.request(1)["status"], "done"); self.assertEqual(self.bot.store.active(10), [])

    async def test_issue_that_github_shows_late(self):
        f = feed.Feed(self.bot); f.post = AsyncMock(); who = {"type": "User", "login": "x", "id": 3, "html_url": "https://x", "avatar_url": "https://x"}
        late = self.gh.issues[1] | dict(created_at="2026-05-01T00:00:00Z", user=who); comment = dict(id=1, created_at="2026-05-01T00:00:00Z", user=who, body="Hi", html_url="https://c", issue_url="https://api/issues/1")
        f.gh = AsyncMock(side_effect=lambda m, path, **k: [] if "releases" in path or "pulls" in path else [comment] if "comments" in path else [late])
        for key in ("since:nest", "comments:nest"): self.bot.store.set(key, "2026-05-01T00:00:20Z")    # créées 20 s avant le dernier passage, qui ne les a pas vues
        for _ in range(2): await f.look("nest"); await f.comments("nest")
        self.assertEqual([c.args[1].title for c in f.post.await_args_list], ["📌 New issue · Issue 1", "[nest] 💬 New comment on #1"])

    async def test_an_unexpected_error_does_not_spin(self):
        f = feed.Feed(self.bot); self.bot.wait_until_ready = AsyncMock(); seen = []
        async def look(repo): seen.append(repo); raise ValueError("broken")
        f.look = look; f.gh = AsyncMock(ready=True, return_value=None)
        c = self.cog; tries = []; await self.link(self.alex); await self.request(self.alex, 1); self.bot.store.move(1, "pending", "comment")
        async def assign(guild, r): tries.append(r["id"]); raise ValueError("broken")
        c.try_assign = assign
        with self.assertLogs(level="ERROR"):
            f.poll.start(); c.follow.start(); await asyncio.sleep(0.3)
        f.poll.cancel(); c.follow.cancel(); self.assertEqual(seen, common.REPOS); self.assertEqual(len(tries), 1)      # un tour, puis on attend le suivant ; un dépôt en panne n'arrête pas les autres

    async def test_github_hiccup(self):
        """Une coupure ou une erreur 502 pendant qu'on attend le code ne fait pas tout recommencer."""
        async def hang_up(reader, writer): await reader.read(1); writer.close()
        server = await asyncio.start_server(hang_up, "127.0.0.1", 0); gh = GitHub()
        with self.assertRaises(GitHubError): await gh.raw("GET", f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}/")
        await gh.close(); server.close(); start = {"device_code": "x", "expires_in": 900, "interval": -1}
        gh.raw = AsyncMock(side_effect=[GitHubError(502, ""), {"error": "authorization_pending"}, {"access_token": "t"}, {"login": "alexdev"}]); self.assertEqual(await gh.device_wait(start), {"login": "alexdev"})
        gh.raw = AsyncMock(side_effect=[{"error": "access_denied"}]); self.assertIsNone(await gh.device_wait(start))

    async def test_people_who_left_while_pip_was_off(self):
        await self.link(self.alex); await self.request(self.alex, 1); self.gh.device_wait = AsyncMock(return_value=dict(id=43, login="samdev", type="User", html_url="https://x", created_at="2020-01-01T00:00:00Z", public_repos=3, followers=1, avatar_url="https://x/y.png")); await self.link(self.sam, "Sam")
        known = self.guild.get_member; self.guild.get_member = lambda uid: None    # la liste des membres peut être incomplète : on demande à Discord
        async def fetch(uid):
            if uid == 10: raise refusal(discord.NotFound, 404, 10007)
            return known(uid)
        self.guild.fetch_member = AsyncMock(side_effect=fetch); await self.cog.on_ready()
        self.assertIsNone(self.bot.store.person(10)); self.assertIsNone(self.bot.store.request(1)); self.assertIsNotNone(self.bot.store.person(11))
        self.guild.fetch_member.side_effect = refusal(); await self.cog.on_ready(); self.assertIsNotNone(self.bot.store.person(11))      # Discord en panne : on ne touche à rien

    async def test_release_written_on_the_website(self):
        """Le site de GitHub enregistre des retours à la ligne Windows."""
        f = feed.Feed(self.bot); f.post = AsyncMock(); await f.released("nest", dict(name="Nest 1", tag_name="v1", html_url="https://x", body="# Nest 1\r\n\r\nHello\r\n\r\n\r\n\r\nBye")); self.assertEqual(f.post.await_args_list[0].args[1].description, "Hello\n\nBye")

    async def test_moderation_rank(self):
        m = moderation.Moderation(self.bot); low, high, top = a_role("a", 1, 21), a_role("b", 2, 22), a_role("c", 3, 23)
        for r in (low, high, top): r.__ge__ = lambda s, o: s.position >= o.position
        mod, peer, user = self.person(30, "mod"), self.person(31, "peer"), self.person(32, "user"); mod.top_role = peer.top_role = high; user.top_role = low
        self.guild.me = self.person(99, "pip"); self.guild.me.top_role = top; self.guild.owner = self.boss
        async def may(target, allowed=True): i = self.act(mod); i.permissions = discord.Permissions(ban_members=allowed); return await m.may(i, "ban_members", target)
        self.assertEqual([await may(user), await may(peer), await may(mod), await may(self.guild.me), await may(self.boss), await may(user, False)], [True, False, False, False, False, False])
    def test_duration(self):
        s = lambda t: (d := moderation.length(t)) and d.total_seconds()
        self.assertEqual([s("10m"), s("1d 12h"), s("1j"), s("40d"), s("abc"), s("10m; x")], [600, 129600, 86400, None, None, None])

    async def test_commands_are_valid(self):
        """Discord refuse tout le lot si une seule commande dépasse ses limites."""
        bot = main.Pip(); bot.store = common.Store(":memory:")
        for c in (contribute.Contribute, welcome.Welcome, moderation.Moderation, feed.Feed): 
            cog = c(bot); cog.cog_load = AsyncMock(); await bot.add_cog(cog)
        names = [c.to_dict(bot.tree) for c in bot.tree.get_commands()]; self.assertGreater(len(names), 22)
        for c in names: self.assertLessEqual(len(c.get("description", "")), 100)
        for target in ("verify", "pick", "mine", "roles"): self.assertIn(target, bot.routes)

if __name__ == "__main__":
    try: unittest.main()
    finally: shutil.rmtree(TMP, ignore_errors=True)
