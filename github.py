"""GitHub, avec le compte bot de Pip (une GitHub App)."""
import asyncio, json, os, time
from urllib.parse import quote
import aiohttp, jwt
from common import ORG

API = "https://api.github.com"

class GitHubError(Exception):
    def __init__(self, status, text): super().__init__(f"GitHub {status}: {text[:200]}"); self.status = status

class GitHub:
    def __init__(self):
        self.app = os.environ.get("GITHUB_APP_ID", ""); self.client_id = os.environ.get("GITHUB_CLIENT_ID", "")
        self.key = os.environ.get("GITHUB_PRIVATE_KEY", "").replace("\\n", "\n")
        self.session = None; self.token, self.until = None, 0; self.lock = asyncio.Lock(); self.cache = {}

    @property
    def ready(self): return bool(self.app and self.key and self.client_id)

    async def raw(self, method, url, token=None, **kwargs):
        if not self.session: self.session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=25), headers={"User-Agent": "open-pokko-pip", "X-GitHub-Api-Version": "2022-11-28"})
        headers = {"Accept": kwargs.pop("accept", "application/json")} | ({"Authorization": f"Bearer {token}"} if token else {})
        try:
            async with self.session.request(method, url, headers=headers, **kwargs) as r:
                text = await r.text()
                if r.status >= 400: raise GitHubError(r.status, text)
                return json.loads(text) if text else None
        except (aiohttp.ClientError, json.JSONDecodeError) as e: raise GitHubError(0, repr(e)) from e  # coupure, ou page d'erreur à la place du JSON

    async def installation(self):
        async with self.lock:
            if time.time() > self.until - 300:
                now = int(time.time())
                me = jwt.encode({"iat": now - 60, "exp": now + 540, "iss": self.app}, self.key, algorithm="RS256")
                where = await self.raw("GET", f"{API}/orgs/{ORG}/installation", me)
                self.token = (await self.raw("POST", f"{API}/app/installations/{where['id']}/access_tokens", me))["token"]
                self.until = time.time() + 3600
        return self.token

    async def __call__(self, method, path, **kwargs):
        return await self.raw(method, API + path, await self.installation(), **kwargs)

    async def open_issues(self, repo):
        """Les issues et pull requests ouvertes, gardées une minute."""
        old = self.cache.get(repo)
        if old and time.time() - old[0] < 60: return old[1]
        items = await self("GET", f"/repos/{ORG}/{repo}/issues", params={"state": "open", "per_page": "100"})
        self.cache[repo] = (time.time(), items)
        return items

    async def issue(self, repo, number): return await self("GET", f"/repos/{ORG}/{repo}/issues/{number}")
    async def user(self, github_id): return await self("GET", f"/user/{github_id}")

    async def assign(self, repo, number, login):
        """Vrai si c'est fait, faux si GitHub attend d'abord un commentaire de la personne."""
        try: await self("GET", f"/repos/{ORG}/{repo}/issues/{number}/assignees/{quote(login)}")
        except GitHubError as e:
            if e.status == 404: return False
            raise
        done = await self("POST", f"/repos/{ORG}/{repo}/issues/{number}/assignees", json={"assignees": [login]})
        self.cache.pop(repo, None)
        return login.lower() in [a["login"].lower() for a in done["assignees"]]

    async def unassign(self, repo, number, login):
        self.cache.pop(repo, None)
        await self("DELETE", f"/repos/{ORG}/{repo}/issues/{number}/assignees", json={"assignees": [login]})

    # Connexion d'une personne : GitHub donne un code à taper sur github.com/login/device.
    async def device_start(self):
        got = await self.raw("POST", "https://github.com/login/device/code", params={"client_id": self.client_id})
        return got if "device_code" in got else None

    async def device_wait(self, start, limit=840):
        """Le compte GitHub de la personne, ou None. Son jeton sert à cette seule lecture, il n'est jamais gardé."""
        wait, end = int(start.get("interval", 5)), time.monotonic() + min(limit, int(start["expires_in"]))
        while time.monotonic() < end:
            await asyncio.sleep(wait + 1)
            try: got = await self.raw("POST", "https://github.com/login/oauth/access_token", params={
                "client_id": self.client_id, "device_code": start["device_code"], "grant_type": "urn:ietf:params:oauth:grant-type:device_code"})
            except (GitHubError, OSError, asyncio.TimeoutError): continue  # un raté de GitHub : le code de la personne est toujours bon
            if "access_token" in got: return await self.raw("GET", f"{API}/user", got["access_token"])
            error = got.get("error")
            if error == "slow_down": wait = int(got.get("interval", wait + 5))
            elif error != "authorization_pending": return None
        return None

    async def close(self):
        if self.session: await self.session.close()
