<p align="center">
  <img src="docs/banner.png" alt="Pip: the bot that looks after the Open-Pokko Discord" width="100%">
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MITNC--1.0-18181c?style=flat-square&labelColor=35353b" alt="MITNC-1.0 license"></a>
  <img src="https://img.shields.io/badge/Python-3.13-18181c?style=flat-square&labelColor=35353b" alt="Python 3.13">
  <img src="https://img.shields.io/badge/RAM-~45%20MB-18181c?style=flat-square&labelColor=35353b" alt="About 45 MB of memory">
  <a href="https://discord.gg/SmmC2MztSM"><img src="https://img.shields.io/badge/Discord-join%20us-18181c?style=flat-square&labelColor=35353b" alt="Join our Discord"></a>
</p>

<p align="center">
  <a href="#your-github-account">Your GitHub account</a> ·
  <a href="#what-pip-does">What Pip does</a> ·
  <a href="#run-your-own">Run your own</a> ·
  <a href="#development">Development</a>
</p>

---

**Pip** looks after the [Open-Pokko Discord](https://discord.gg/SmmC2MztSM). It welcomes people, helps the team keep the place nice, and links Discord to GitHub: pick an issue from a menu, a maintainer says yes, and it is assigned to you.

## Your GitHub account

To give you an issue, Pip has to know which GitHub account is yours. You type a short code on github.com, and GitHub tells Pip who you are. Here is exactly what happens, so you can decide.

- **Pip reads your public profile, once**: name of the account, age, number of public repositories and followers. The call is in [`github.py`](github.py), in `device_wait`.
- **Pip never sees your password**, your e-mail or your private repositories.
- **The access is thrown away right after.** It is never written anywhere.
- **GitHub's page mentions "act on your behalf".** It shows that text for every GitHub App. This app can only touch the issues and pull requests of Open-Pokko, and Pip uses its own account, `open-pokko-pip[bot]`, for that. Never yours.

**What Pip keeps**, in a small database on our server: your Discord ID, your GitHub ID and account name, the first name you gave, and your requests.

**Who sees it:** anyone on the server can see your GitHub account name with `/whois`. The team also sees your first name, the sentence about you and your requests.

**To leave:** `/unlink` deletes all of that from the database, and so does leaving the server. Two things stay: moderation warnings, and messages already posted in the team's channels. Ask a maintainer if you want those removed. You can also [remove the app on GitHub](https://github.com/settings/apps/authorizations).

## What Pip does

<p align="center">
  <img src="docs/welcome.png" alt="The welcome card, with the person's picture and name" width="80%">
</p>

| | |
|---|---|
| **Contribute** | `/verify`, `/contribute`, `/mywork`, `/whois`, `/unlink`. Two issues at a time, and news after two weeks |
| **Welcome** | A card, a private message, roles to pick, a hand in the help forum |
| **Moderation** | `/warn`, `/mute`, `/kick`, `/ban`, `/clear`, `/lock`, `/slowmode`, and "Report to the team" on any message |
| **Logs** | Arrivals, departures, sanctions, role changes, edited and deleted messages with their text. Only the team reads them |
| **GitHub news** | Commits, issues, pull requests, comments, stars, forks and releases, two minutes at most after they happen. No webhook to set up |

Pip answers in French to people whose Discord is in French, and in English to everyone else.

## Run your own

Pip is made for our server, but nothing stops you from adopting it. You need Docker.

1. Create a bot on the [Discord portal](https://discord.com/developers/applications). In **Bot**, turn on **Server Members** and **Message Content**, then invite it.
2. `cp .env.example .env`, and fill in `DISCORD_TOKEN`, `DISCORD_GUILD_ID`, `GITHUB_ORG` and `GITHUB_REPOS`.
3. `python3 create_github_app.py your-organization` creates its GitHub account, then `cat github.env >> .env`.
4. `docker compose up -d --build`

Pip finds its places by name. Channels: `general`, `announcements`, `github`, `requests`, `logs`, `mod-log`, and the forums `help` and `join-the-crew`. Roles: `Maintainer`, `Moderator`, `Contributor`, `Verified`. Whatever is missing is simply skipped, and written in `docker logs pip-discord`. Its own role must be above the ones it gives.

Without GitHub keys, everything else still works.

## Development

```sh
pip install -r requirements.txt
python test_pip.py
```

The tests use a fake Discord and a fake GitHub: no token needed.

## Contributing

Issues and pull requests are welcome: start with the [guide](https://github.com/open-pokko/.github/blob/main/CONTRIBUTING.md). Found a security problem? [Report it privately](https://github.com/open-pokko/.github/blob/main/SECURITY.md).

## License

[MITNC-1.0](LICENSE): MIT-style terms for everyone except Anthropic, PBC. It is source-available, not an OSI-approved open source license. Third-party code keeps its own license, and versions published before this change stay under MIT. The Geist font is under the [SIL Open Font License](assets/OFL.txt).
