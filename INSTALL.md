# INSTALL: Telegram connector for Claude

Brings up chigwell's telegram-mcp, unchanged and read-only, behind an API-key gateway and Caddy (HTTPS), and connects it to Claude as a custom connector.

```text
Claude ──HTTPS──> Caddy :443 ──> gateway :8000 (key check, read-only filter) ──> telegram-mcp :8765 (internal) ──> Telegram
```

Placeholders used below:

| Placeholder | Meaning | Example |
| --- | --- | --- |
| `HOST` | Public hostname of the server | `yourname.duckdns.org` |
| `PATH` | Public MCP path (`MCP_PATH`), not secret | `telemcp` |
| `KEY` | API key / secret (`MCP_API_KEY`, `MCP_SECRET_PATH`) | 43 random chars |
| `SERVER` | SSH target | `op@1.2.3.4` |

---

## 0. Prerequisites

- Linux VPS with Docker, Docker Compose v2 and git.
- Ports **80** and **443** open to the internet (Caddy needs 80 for the Let's Encrypt challenge).
- A Telegram account and the Telegram app on your phone.
- A hostname pointing at the server (step 1).

## 1. Hostname (DuckDNS)

1. Sign in at duckdns.org (GitHub, Google, etc.).
2. Add a subdomain, e.g. `yourname` → `yourname.duckdns.org`.
3. Set its IP to the server's public IP.
4. Only if the server's IP can change: add a cron job on the server that calls DuckDNS's update URL with your DuckDNS token. A VPS with a fixed IP doesn't need this.

Own domain instead: an A record such as `tg.example.com → server IP` works the same.

Check: `dig +short HOST` returns the server IP.

## 2. Telegram API credentials

1. Go to my.telegram.org, sign in with your phone number.
2. **API development tools** → create an app (any title/short name, platform "Other").
3. Keep the **api_id** and **api_hash**.

## 3. Put the files on the server

The connector bundle is `telegram-connector.tar.gz` (Caddyfile, docker-compose.yml, gateway/, env templates, this file).

From your computer:

```bash
scp telegram-connector.tar.gz SERVER:~
```

On the server:

```bash
cd ~ && tar xzf telegram-connector.tar.gz && cd telegram-connector
git clone https://github.com/chigwell/telegram-mcp.git
cd telegram-mcp && git checkout "$(git tag --sort=-creatordate | head -1)" && cd ..
```

Resulting layout:

```text
telegram-connector/
  docker-compose.yml  Caddyfile  INSTALL.md  README.md
  env.example  gateway.env.example  telegram.env.example
  gateway/        gateway.py  Dockerfile  requirements.txt
  telegram-mcp/   chigwell's repo, unchanged
```

## 4. Settings files

```bash
cp env.example .env
cp gateway.env.example gateway.env
cp telegram.env.example telegram.env
chmod 600 .env gateway.env telegram.env
```

**`.env`** (read by docker compose)

```ini
DOMAIN=HOST
```

**`gateway.env`** (gateway only)

```ini
MCP_API_KEY=KEY          # sent by Claude as "Authorization: Bearer KEY"
MCP_SECRET_PATH=KEY      # makes https://HOST/PATH/KEY work with no header
MCP_PATH=PATH            # public path, e.g. telemcp. NOT the secret.
```

Generate and write the key without printing it:

```bash
NEW=$(python3 -c 'import secrets;print(secrets.token_urlsafe(32))') \
  && sed -i "s|^MCP_API_KEY=.*|MCP_API_KEY=$NEW|; s|^MCP_SECRET_PATH=.*|MCP_SECRET_PATH=$NEW|" gateway.env \
  && unset NEW
```

Rules: each value at least 32 characters; `MCP_SECRET_PATH` only letters, digits, `-`, `_`. One value for both is fine. Never paste the key into chats or tickets.

**`telegram.env`** (telegram-mcp only)

```ini
TELEGRAM_API_ID=<api_id>
TELEGRAM_API_HASH=<api_hash>
TELEGRAM_SESSION_STRING=      # filled in step 5
TELEGRAM_ALLOWED_CHAT_IDS=    # optional: limit visible chats (ids, -100... ids, @usernames)
```

## 5. Telegram session string

Run chigwell's generator on the server in a throwaway uv container (no Python setup needed on the host):

```bash
docker run --rm -it --env-file telegram.env \
  -v "$PWD/telegram-mcp:/app" -w /app \
  ghcr.io/astral-sh/uv:python3.12-bookworm-slim \
  uv run session_string_generator.py --qr
```

- `-it` is required (QR code and prompts).
- Scan the QR in the Telegram app: **Settings > Devices > Link Desktop Device**. Use `--phone` instead of `--qr` for a login code.
- Paste the printed string into `TELEGRAM_SESSION_STRING` in `telegram.env`.
- It may leave a `.venv` in `telegram-mcp/`; harmless.

The session string is full access to the Telegram account. Keep it only in `telegram.env`.

## 6. Start

```bash
docker compose up -d --build
docker compose logs -f telegram gateway
```

Healthy logs:

- telegram: `TELEGRAM_EXPOSED_TOOLS hides N tool(s)` (write tools hidden), `Connection to ... complete!`, `Running MCP server (http) on 0.0.0.0:8765`.
- gateway: `Starting MCP server 'telegram' with transport 'http' on http://0.0.0.0:8000/PATH`. If the path shown is not your `PATH`, `MCP_PATH` is wrong.

A stream of 404s for `/.env`, `/.git/HEAD`, `/wp-admin/...` etc. is internet scanners. 404 is the correct answer.

## 7. Verify

From any machine:

```bash
# No key: must print 401
curl -s -o /dev/null -w '%{http_code}\n' -X POST https://HOST/PATH

# With key: must return an initialize result with "serverInfo":{"name":"telegram",...}
curl -s -X POST https://HOST/PATH \
  -H "Authorization: Bearer KEY" \
  -H 'content-type: application/json' -H 'accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"curl","version":"1"}}}'
```

Secret-URL variant: send the second request to `https://HOST/PATH/KEY` without the header.

Tip: avoid leaving the key in shell history (`HISTCONTROL=ignorespace` and prefix the command with a space, or read it from the file).

## 8. Connect Claude

1. Claude Duet: **Settings > Plugins** (or **Connections**) → **Add custom connector**. claude.ai: **Settings > Connectors**.
2. Name: `Telegram`.
3. If the dialog has **Request headers**: URL `https://HOST/PATH`, header `Authorization`, value `Bearer KEY`.
   Otherwise: URL `https://HOST/PATH/KEY`.
4. Leave OAuth fields empty. Use `https`, not `http`.
5. Test: "List my Telegram channels".

## Operations

| Task | Command |
| --- | --- |
| Rotate the key | edit `gateway.env` (step 4 one-liner), then `docker compose up -d --force-recreate gateway`, then update the connector in Claude |
| Check the gateway sees the new key | `docker compose exec gateway printenv MCP_API_KEY` |
| Cut access immediately | `docker compose stop gateway` |
| Upgrade telegram-mcp | `cd telegram-mcp && git fetch --tags && git checkout <new tag> && cd .. && docker compose up -d --build telegram` |
| Revoke Telegram access | Telegram app → **Settings > Devices** → end the session; make a new one with step 5 |

`--force-recreate` only reloads `gateway.env`; it does not change it. Edit the file first.

## Hardening (optional)

- `TELEGRAM_ALLOWED_CHAT_IDS` in `telegram.env` hides every other chat.
- Uncomment the block in `Caddyfile` and change its `path` to `/PATH*` to accept MCP calls only from Anthropic's range `160.79.104.0/21`. Breaks Claude Code from your own machine and doesn't work behind Cloudflare's proxy.
- Write tools are hidden twice: `TELEGRAM_EXPOSED_TOOLS=read-only` in compose and the gateway's read-only filter. Don't change either.

## Troubleshooting

| Symptom | Cause / fix |
| --- | --- |
| `cp: cannot stat 'env.example'` | Bundle not unpacked into `telegram-connector/` (step 3). |
| Gateway log shows an unexpected path | `MCP_PATH` holds the wrong value (e.g. the secret). Set `MCP_PATH=PATH`, recreate the gateway. |
| 401 with the key | Key in Claude or curl doesn't match `gateway.env`, or gateway not recreated after editing. |
| 404 on your URL | Wrong `PATH` or secret in the URL. |
| Gateway exits at start | Neither `MCP_API_KEY` nor `MCP_SECRET_PATH` set, a value under 32 chars, or bad characters in the secret. |
| telegram logs: invalid Host header | Remove `MCP_ALLOWED_HOSTS` from `docker-compose.yml` (no ports are published anyway). |
| telegram won't start, names a tool | Unknown name in `TELEGRAM_EXPOSED_TOOLS`. Keep `read-only`. |
| No HTTPS certificate | DNS not pointing at the server yet, or port 80/443 blocked. `docker compose logs caddy`. |
| Telegram ended the session | Make a new session string (step 5), `docker compose up -d telegram`. |
