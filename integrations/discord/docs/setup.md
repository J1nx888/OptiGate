# Discord application setup

How an admin registers a Discord application, gives it OptiGate's redirect address, adds its bot, and gives OptiGate the Client ID, secret and bot token, plus what OptiGate does with each. Read it when setting up the Discord integration or when changing anything about the credentials.

**Source:** `integrations/discord/admin.py` (`set_credentials`, `remove_credentials`, `set_bot_token`, `remove_bot_token`), `accounts.py` (`OAuthApp`: the redirect address, the consent screen, the token exchange), `lookup.py` (`GuildPreview`), `config.py`, `backup.py`, `webapi.py`; the dashboard side in `spa/src/integrations/discord/Setup.tsx`, `CredentialsForm.tsx`, `BotTokenForm.tsx`, `RedirectAddress.tsx` and the `setup.*` and `server.discord.credentials.*` / `bot_token.*` strings in its `text.json`

**Related:** [What the integration does](features.md) · [Its tables](schema.md) · Design record

## At a glance

- **Join control needs none of this.** Discord's invite lookup needs no login, so the integration can be turned on and servers approved with nothing set up.
- **The Client ID and Client Secret** are for one optional part: the servers a child is already in. A child connects their account from the Kids Dashboard; without the pair, the Kids Dashboard doesn't offer it.
- **The bot token** is for naming a server known only by its id (one a child previewed or joined from Discover). Without it, such a server shows as "Server &lt;id&gt;". The bot never joins a server, reads a message or needs any permission.
- All three come from **one application** registered in Discord's Developer Portal with a **parent's** Discord account. It is free.
- The dashboard is the **only** way OptiGate gets them: Integrations > Discord > Setup. No `.env` entry, file or command-line setting.
- The secret and the bot token are stored **encrypted** and never sent back to a browser, put in a URL, a log line or an error. The page shows only "Set" or "Not set". A full backup carries all three only inside its passphrase-encrypted `secrets.enc`.
- Use a **fresh application for each install** (design Q9); don't reuse a test one.

## Setup steps

These follow Discord's Developer Portal as used while building this (November 2026). If a label differs, Discord may have renamed it.

### Step 1: register the application

1. Open [discord.com/developers/applications](https://discord.com/developers/applications), signed in with the **parent's** Discord account (the account owns the application; no child's account is used).
2. Choose **New Application**, give it a name (for example `OptiGate` and your family name), accept Discord's terms and choose **Create**. A child sees this name on Discord's consent screen when they connect.

### Step 2: the redirect address, Client ID and secret

1. Open **OAuth2**.
2. Under **Redirects**, choose **Add Redirect** and enter the address shown on OptiGate's Discord page: **Setup**, then **Change** beside "Discord app details". On a standard install it is `https://optigate.home/kids/api/v1/discord/connected`. It must match exactly. Save the change.
3. Copy the **Client ID**.
4. Choose **Reset Secret** and copy the **Client Secret**. Discord shows it once; resetting it again cancels the old one, and every connected account then needs connecting again.

### Step 3: the bot token (optional)

1. Open **Bot**.
2. Turn **Public Bot** off: nobody else should be able to add it anywhere.
3. Leave every **Privileged Gateway Intent** off. The bot is never invited to a server.
4. Choose **Reset Token** and copy the token. Discord shows it once.

### Step 4: give them to OptiGate

1. In the OptiGate dashboard, go to **Integrations > Discord** and open **Setup**.
2. Choose **Change** beside "Discord app details", paste the **Client ID** and **Client Secret** and choose **Save**.
3. Choose **Change** beside "Bot token", paste the token and choose **Save and check**: OptiGate asks Discord who the bot is before keeping it.
4. Turn Discord on for each child in **Children**. A child then sees **Connect Discord** on their Kids Dashboard.

## Messages after saving

| Message (`code`) | Meaning | Saved? |
|---|---|---|
| "Client ID and secret saved." (`discord.credentials.saved`) | Both look right. Discord checks them when a child first connects | Yes |
| "That doesn't look like a Discord Client ID." / "...Client Secret." (`discord.credentials.bad_client_id`, `bad_secret`) | Not 17 to 20 digits / not 20 to 64 letters, digits, `_` or `-` | No |
| "Bot token saved and checked." (`discord.bot_token.saved`) | Discord accepted the token | Yes |
| "That doesn't look like a Discord bot token." (`discord.bot_token.bad`) | Not 50 to 100 letters, digits, `.`, `_` or `-` | No, nothing sent to Discord |
| "Discord rejected that bot token..." (`discord.bot_token.rejected`) | Discord refused it | No |
| "Couldn't reach Discord. Try again in a minute." (`discord.unreachable`) | No answer from Discord | No |
| "The secret can't be stored safely on this install right now..." (`discord.credentials.cannot_store`) | The encryption key for stored secrets isn't available; the dashboard container's log says why | No; never stored readable instead |

## What a connect sends to Discord

- The consent screen: `https://discord.com/oauth2/authorize` with the Client ID, `scope=identify guilds`, the redirect address, `prompt=consent` and a one-time `state`.
- The exchange and the daily refresh: `POST /api/v10/oauth2/token` with the Client ID and secret (HTTP Basic), from the box, never from the child's browser.
- The reads: `GET /api/v10/users/@me` (account id and username) and `GET /api/v10/users/@me/guilds` (the servers).
- Disconnect: `POST /api/v10/oauth2/token/revoke`.

## Changing or removing them

- **Remove Client ID and Secret** and **Remove bot token**, in Setup, delete them. Connected accounts stay listed, but their daily check stops until a pair is saved again.
- A **new secret** at Discord cancels the old one: paste the new one; each child connects again.
- **A different household address** (the Kids Dashboard's origin) changes the redirect address: add the new one at Discord.
- **Deleting the application** at Discord ends every connected account; Disconnect each child on the admin page so OptiGate forgets them too.
