#!/usr/bin/env python3
"""Creates Pip's own GitHub account (a GitHub App) in a few clicks, and writes its keys to github.env.

    python3 create_github_app.py my-organization

Nothing to install. The page only listens on this computer, and the keys never leave it."""
import html, http.server, json, os, secrets, sys, time, urllib.error, urllib.parse, urllib.request, webbrowser
from pathlib import Path

if len(sys.argv) != 2 or not sys.argv[1].replace("-", "").isalnum(): sys.exit(__doc__)
ORG, PORT, STATE = sys.argv[1], 8765, secrets.token_urlsafe(24)
FILE = Path(__file__).resolve().parent / "github.env"
MANIFEST = dict(name=f"{ORG} Pip"[:34], url=f"https://github.com/{ORG}", description="I'm Pip! I assign issues to the people who ask for them on Discord.", public=False,
                redirect_url=f"http://localhost:{PORT}/done", hook_attributes=dict(url="https://example.com/unused", active=False), default_events=[],
                default_permissions=dict(issues="write", pull_requests="write", contents="read", metadata="read"))
got = {}
PAGE = """<!doctype html><meta charset=utf-8><title>Pip</title><style>body{background:#0b0b0d;color:#f5f5f5;font:17px/1.6 system-ui;display:grid;place-items:center;min-height:100vh;margin:0}main{max-width:34rem;padding:2rem}
button,a{display:inline-block;background:#ff6b4a;color:#161210;border:0;border-radius:12px;padding:.8rem 1.4rem;font:600 17px system-ui;cursor:pointer;text-decoration:none}li{margin:.8rem 0}</style><main>%s</main>"""

def ask(url, data=b""):
    request = urllib.request.Request(url, data, method="POST", headers={"Accept": "application/json", "User-Agent": "open-pokko-pip"})
    try:
        with urllib.request.urlopen(request, timeout=20) as answer: return json.load(answer)
    except urllib.error.HTTPError as error: return dict(error=error.code)

def save(app):
    with os.fdopen(os.open(FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        f.write(f"GITHUB_APP_ID={app['id']}\nGITHUB_CLIENT_ID={app['client_id']}\nGITHUB_PRIVATE_KEY={app['pem'].strip().replace(chr(10), chr(92) + 'n')}\n")

def steps():
    slug = html.escape(got["slug"])
    return f"""<h1>Two more clicks</h1><ol><li><a target=_blank href="https://github.com/organizations/{ORG}/settings/apps/{slug}">Open the settings</a><br>Tick <b>Enable Device Flow</b>, then <b>Save changes</b>.</li>
<li><a target=_blank href="https://github.com/apps/{slug}/installations/new">Install it</a><br>Choose <b>{ORG}</b> and your repositories.</li></ol>"""

class Page(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args): pass
    def do_GET(self):
        where = urllib.parse.urlparse(self.path); query = urllib.parse.parse_qs(where.query)
        if where.path == "/":
            body = f"""<h1>Pip's GitHub account</h1><p>GitHub opens with everything filled in. You only have to confirm.</p>
<form method=post action="https://github.com/organizations/{ORG}/settings/apps/new?state={STATE}"><input type=hidden name=manifest value="{html.escape(json.dumps(MANIFEST))}"><button>Create it on GitHub</button></form>"""
        elif where.path == "/done" and query.get("state") == [STATE] and "code" in query:
            if not got:
                app = ask(f"https://api.github.com/app-manifests/{urllib.parse.quote(query['code'][0], safe='')}/conversions")
                if "pem" in app: got.update(app); save(app)
            body = steps() if got else "<h1>GitHub refused</h1><p>Start again from the first page.</p>"
        else: return self.send_error(404)
        data = (PAGE % body).encode()
        self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8"); self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)

if __name__ == "__main__":
    if FILE.exists(): sys.exit(f"{FILE} already exists. Delete it to start again.")
    server = http.server.HTTPServer(("127.0.0.1", PORT), Page); server.timeout = 3
    print(f"Open http://localhost:{PORT} on this computer", flush=True); webbrowser.open(f"http://localhost:{PORT}")
    end, last = time.time() + 3600, 0
    while time.time() < end:
        server.handle_request()
        if got and time.time() - last > 6:
            last = time.time()
            if "device_code" in ask(f"https://github.com/login/device/code?client_id={got['client_id']}"): sys.exit(print(f"Ready. Now: cat {FILE.name} >> .env"))
    sys.exit("An hour went by. Start again when you want.")
