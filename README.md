# Telegram connector: chigwell's telegram-mcp behind an API key

This runs chigwell's telegram-mcp, unchanged and in read-only mode, behind a small gateway that checks an API key, so Claude can read your Telegram chats and channels, private ones included. telegram-mcp itself is never exposed to the internet.

The files are in your project folder under telegram-mcp. Replace tg.example.com with your own hostname everywhere below.

See `my-reaction.patch` if you'd like to see your reactions too. It helps agent to learn what do you like or interested in.

## How it works

Claude → `https://tg.example.com/mcp` → Caddy (HTTPS) → gateway (API key check) → telegram-mcp → Telegram

- **telegram-mcp:** chigwell's server, built from its own Dockerfile with no code changes. It runs streamable HTTP with `TELEGRAM_EXPOSED_TOOLS=read-only`, on a private Docker network with no published ports. Its README warns that its HTTP endpoint has no authentication, which is why nothing reaches it except the gateway.
- **Gateway:** `gateway/gateway.py`, about 110 lines on FastMCP. It forwards Claude's requests to telegram-mcp only when they carry your key. A missing or wrong key gets a 401, and any other address gets a 404.
- **Read-only check:** the gateway lists and runs only tools that telegram-mcp marks as read-only, so a write tool stays blocked even if `TELEGRAM_EXPOSED_TOOLS` gets changed.
- **Separate secrets:** the Telegram session string goes only to telegram-mcp, and the key goes only to the gateway. Caddy can reach the gateway but not telegram-mcp.

## Two ways to pass the key

Claude's custom connectors can send a fixed header, but that option is in beta and only some accounts see it. So the gateway takes the key either way, and you set the one your account can use:

| Way | Connector URL | Setting in `gateway.env` |
| --- | --- | --- |
| Header `Authorization: Bearer <key>` | `https://tg.example.com/mcp` | `MCP_API_KEY` |
| Secret in the URL | `https://tg.example.com/mcp/<secret>` | `MCP_SECRET_PATH` |

To find out which one you have, open **Add custom connector** in Claude and look for a **Request headers** section (it may be under advanced settings). If it's there, use the header. If not, use the secret URL.

The header is the safer choice, because a secret in a URL is easier to leak through logs, screenshots or a copied link. The gateway never writes the secret to its logs, and Caddy keeps no access log unless you turn one on.

## What you need

- A VPS with Docker, Docker Compose and git, with ports 80 and 443 open
- A domain or subdomain you can point at it, such as `tg.example.com`
- Your Telegram account, with the app open on your phone

## Step 1: Telegram API credentials

1. Go to my.telegram.org and sign in with your phone number.
2. Open **API development tools** and create an app. Any title and short name will do; platform can be "Other".
3. Note the **api_id** (a number) and **api_hash**.

## Step 2: Set up the folder on the server

1. Point a DNS A record for `tg.example.com` at the VPS.
2. Copy the telegram-mcp folder from your project to the server as `telegram-connector`, then clone chigwell's server inside it and pin a release:

```bash
cd telegram-connector
git clone https://github.com/chigwell/telegram-mcp.git
cd telegram-mcp
git tag --sort=-creatordate | head -1      # the newest release tag
git checkout <that tag>
cd ..
```

3. Create the three settings files from the templates and lock them down:

```bash
cp env.example .env
cp gateway.env.example gateway.env
cp telegram.env.example telegram.env
chmod 600 .env gateway.env telegram.env
python3 -c 'import secrets; print(secrets.token_urlsafe(32))'   # run once per key or secret
```

4. Fill them in:
    - `.env`: `DOMAIN`
    - `gateway.env`: `MCP_API_KEY` or `MCP_SECRET_PATH` (or both), each a fresh value from the command above
    - `telegram.env`: `TELEGRAM_API_ID` and `TELEGRAM_API_HASH`. Leave `TELEGRAM_SESSION_STRING` empty for now.

The folder should end up like this:

```text
telegram-connector/
  docker-compose.yml  Caddyfile  .env  gateway.env  telegram.env
  gateway/            gateway.py  Dockerfile  requirements.txt
  telegram-mcp/       chigwell's repo, unchanged
```

## Step 3: Make the Telegram session string

Use chigwell's own generator, on the server, so Telegram sees the login come from the same IP the server uses. Telegram is less likely to end a session that way. Its README runs it with uv:

```bash
cd telegram-mcp
uv run session_string_generator.py --qr     # or --phone for a login code instead
cd ..
```

With `--qr`, scan the code in the Telegram app under **Settings > Devices > Link Desktop Device**. Copy the session string it prints into `TELEGRAM_SESSION_STRING` in `telegram.env`.

The session string is full access to your Telegram account, whatever tools the server exposes. Keep it only in `telegram.env`.

## Step 4: Start it and check the key

```bash
docker compose up -d --build
docker compose logs -f telegram gateway     # Ctrl+C to stop following
```

From any machine, a request without the key should get 401, and one with it should get 200:

```bash
curl -s -o /dev/null -w '%{http_code}\n' -X POST https://tg.example.com/mcp
curl -s -X POST https://tg.example.com/mcp \
  -H "Authorization: Bearer YOUR_KEY" \
  -H 'content-type: application/json' -H 'accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"curl","version":"1"}}}'
```

For the secret URL, send the second request to `https://tg.example.com/mcp/YOUR_SECRET` without the header.

## Step 5: Add the connector in Claude

1. In Claude Duet, open **Settings > Plugins** (or **Connections**) and choose **Add custom connector**. On claude.ai it's **Settings > Connectors**.
2. Name it "Telegram".
3. Either:
    - **With Request headers:** URL `https://tg.example.com/mcp`, header name `Authorization`, value `Bearer YOUR_KEY`
    - **Without them:** URL `https://tg.example.com/mcp/YOUR_SECRET`
4. Leave the OAuth fields empty, add it, and try: "List my Telegram channels".

## Security notes

- **Session string:** anyone with it can read, send and delete as you. If it leaks, end the session in Telegram under **Settings > Devices** and make a new one.
- **The key:** anyone who has it can read your Telegram through this server. If it leaks, put a new value in `gateway.env`, run `docker compose up -d gateway`, and update the connector in Claude.
- **Read-only:** telegram-mcp's read-only mode hides write tools, and the gateway blocks any tool not marked read-only. Its README is clear that this limits the tools, not the session itself, so keep both images updated.
- **Narrow it further (optional):** set `TELEGRAM_ALLOWED_CHAT_IDS` in `telegram.env` to chat ids, `-100...` supergroup ids or `@usernames`. Every other chat becomes invisible to Claude.
- **Lock it to Anthropic (optional):** the commented block in `Caddyfile` makes `/mcp` answer only Anthropic's range, `160.79.104.0/21`, so a leaked key alone isn't enough. This also blocks Claude Code on your own machine, and it doesn't work behind Cloudflare's proxy, where every request comes from Cloudflare.
- **Cutting access fast:** `docker compose stop gateway`.
- **Where the data goes:** whatever Claude reads becomes part of your conversation with Claude.

## Without opening ports: Cloudflare Tunnel

If you'd rather not expose 80 and 443, drop the `caddy` service, run `cloudflared` on the `edge` network instead, and point a public hostname at `http://gateway:8000`. Make sure Cloudflare's Bot Fight Mode and WAF challenges don't apply to this hostname, because Anthropic's servers can't solve a challenge page.

## Troubleshooting

- **Claude says it couldn't reach the server:** run the two checks in Step 4. A 401 with the key means the key in Claude doesn't match `gateway.env`; a 404 means the URL path or secret is wrong.
- **The gateway won't start:** it needs `MCP_API_KEY` or `MCP_SECRET_PATH`, each at least 32 characters, and the secret may only hold letters, digits, `-` and `_`.
- **Tools fail and the telegram logs mention an invalid Host header:** telegram-mcp's DNS-rebinding check is refusing the gateway. Remove the `MCP_ALLOWED_HOSTS` line from `docker-compose.yml`; the server still has no published ports.
- **telegram-mcp won't start and names a tool:** an unknown name in `TELEGRAM_EXPOSED_TOOLS` stops startup on purpose. Keep it at `read-only`.
- **Telegram ended the session:** make a new session string with Step 3.

## What was tested

I ran the gateway locally against a stand-in server that had one read tool and one send tool. With the right header, and with the right secret URL, it listed and ran only the read tool and refused the send tool. No key or a wrong key got 401, a wrong secret or any other path got 404, and the secret never showed up in its logs. I couldn't build the Docker images or run chigwell's server here, so the first real run is yours.
