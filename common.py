"""Ce que tous les modules partagent : réglages, base, textes, recherche de salons et de rôles."""
import os, sqlite3, time
from pathlib import Path
import discord

HERE = Path(__file__).resolve().parent
DATA = Path(os.environ.get("PIP_DATA", HERE / "data"))
ORG = os.environ.get("GITHUB_ORG", "open-pokko")
REPOS = os.environ.get("GITHUB_REPOS", "open-pokko nest burrow den chirp shop mini-apps pip website .github").split()
GUIDE = f"https://github.com/{ORG}/.github/blob/main/CONTRIBUTING.md"
SOURCE = "https://github.com/open-pokko/pip"
CORAL, AMBER, MINT, SKY, VIOLET, PINK, GREY, RED = 0xFF6B4A, 0xF59E0B, 0x10B981, 0x3B82F6, 0x8B5CF6, 0xEC4899, 0x64748B, 0xDC2626

MAX_ISSUES = 2            # demandes et issues en cours, par personne
COMMENT_DAYS = 7          # délai pour laisser un commentaire sur l'issue (GitHub l'exige pour assigner)
NUDGE_DAYS = 14           # sans pull request au bout de ce délai, Pip prend des nouvelles
STAFF = ("Maintainer", "Moderator")
INTERESTS = [("Pok maker", "mochi", "I make Poks", "Je crée des Poks"), ("Web", "pok_gem", "TypeScript, React", "TypeScript, React"),
             ("Rust", "pok_star", "Nest, Burrow, Den", "Nest, Burrow, Den"), ("Python", "pok_leaf", "Chirp", "Chirp"),
             ("Docs & translation", "pok_cloud", "Words matter", "Les mots comptent"),
             ("Releases", "pip_party", "Ping me when a version is out", "Me prévenir des nouvelles versions"),
             ("New issues", "zuzu", "Ping me when there is something to pick up", "Me prévenir des issues à prendre")]


class Store:
    def __init__(self, path=None):
        DATA.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path or DATA / "pip.db", isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            PRAGMA journal_mode = WAL;
            CREATE TABLE IF NOT EXISTS people (discord_id INTEGER PRIMARY KEY, github_id INTEGER UNIQUE NOT NULL, login TEXT NOT NULL,
                first_name TEXT NOT NULL, linked_at REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS requests (id INTEGER PRIMARY KEY, discord_id INTEGER NOT NULL, repo TEXT NOT NULL, number INTEGER NOT NULL,
                kind TEXT NOT NULL, title TEXT NOT NULL, plan TEXT NOT NULL, status TEXT NOT NULL, created REAL NOT NULL, updated REAL NOT NULL,
                decided_by INTEGER, message_id INTEGER, nudged INTEGER NOT NULL DEFAULT 0);
            CREATE UNIQUE INDEX IF NOT EXISTS one_active ON requests (repo, number, discord_id) WHERE status IN ('pending', 'comment', 'assigned');
            CREATE TABLE IF NOT EXISTS warnings (id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, mod_id INTEGER NOT NULL, reason TEXT NOT NULL, at REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        """)

    def one(self, sql, *args): return self.db.execute(sql, args).fetchone()
    def all(self, sql, *args): return self.db.execute(sql, args).fetchall()
    def run(self, sql, *args): return self.db.execute(sql, args)
    def get(self, key, default=None):
        row = self.one("SELECT value FROM kv WHERE key = ?", key)
        return row["value"] if row else default
    def set(self, key, value): self.run("INSERT INTO kv VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value", key, str(value))

    def person(self, discord_id): return self.one("SELECT * FROM people WHERE discord_id = ?", discord_id)
    def request(self, rid): return self.one("SELECT * FROM requests WHERE id = ?", rid)
    def active(self, discord_id): return self.all("SELECT * FROM requests WHERE discord_id = ? AND status IN ('pending', 'comment', 'assigned') ORDER BY id", discord_id)
    def move(self, rid, frm, to, by=None):
        """Change l'état d'une demande, une seule fois même si deux personnes cliquent ensemble."""
        return self.run("UPDATE requests SET status = ?, updated = ?, decided_by = COALESCE(?, decided_by) WHERE id = ? AND status = ?", to, time.time(), by, rid, frm).rowcount == 1


bare = lambda name: name.split("・")[-1].strip().lower()
def channel(guild, name): return next((c for c in guild.channels if bare(c.name) == name and not isinstance(c, discord.CategoryChannel)), None)
def role(guild, name): return next((r for r in guild.roles if r.name.lower() == name.lower() and not r.managed), None)
def emoji(guild, name, fallback="🍊"): return discord.utils.get(guild.emojis, name=name) or fallback
def is_staff(member): return isinstance(member, discord.Member) and (member.guild_permissions.administrator or any(r.name in STAFF for r in member.roles))
def is_maintainer(member): return isinstance(member, discord.Member) and (member.guild_permissions.administrator or any(r.name == "Maintainer" for r in member.roles))
def link(name, guild):
    c = channel(guild, name)
    return c.mention if c else f"#{name}"
def cut(text, size): return text if len(text) <= size else text[:size - 1].rstrip() + "…"
def safe(text): return discord.utils.escape_mentions(discord.utils.escape_markdown(str(text)))
def tr(where, en, fr):
    """L'anglais, ou le français si le Discord de la personne est en français."""
    return fr if str(getattr(where, "locale", "")).startswith("fr") else en

def card(text="", title=None, color=CORAL, **more): return discord.Embed(title=title, description=text, color=color, **more)

def buttons(*items):
    """Des boutons sans mémoire : leur action est dans leur identifiant (voir main.py), ils survivent aux redémarrages."""
    view = discord.ui.View(timeout=None)
    for label, target, *rest in items:
        style, icon = (rest + [None, None])[:2]
        if target.startswith("http"): view.add_item(discord.ui.Button(label=label, url=target, emoji=icon))
        else: view.add_item(discord.ui.Button(label=label, custom_id=target, style=style or discord.ButtonStyle.secondary, emoji=icon))
    return view

class Form(discord.ui.Modal):
    """Un formulaire : s'il échoue, la personne le sait, comme pour un bouton."""
    async def on_error(self, interaction, error): await interaction.client.oops(interaction, error)

async def tell(interaction, text="", **kwargs):
    """Réponse que seule la personne voit."""
    if text: kwargs["embed"] = card(text, color=kwargs.pop("color", CORAL), title=kwargs.pop("title", None))
    if interaction.response.is_done(): return await interaction.followup.send(ephemeral=True, wait=True, **kwargs)
    await interaction.response.send_message(ephemeral=True, **kwargs)

async def dm(user, **kwargs):
    try: await user.send(**kwargs); return True
    except (discord.Forbidden, discord.HTTPException): return False
