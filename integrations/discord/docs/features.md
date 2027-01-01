# What the Discord integration does

How OptiGate decides a Discord join or preview, what it changes on the network, what the parent and the child see, and where each part lives. Read it before changing the check, the Report's Discord rows, the Kids Dashboard's Discord parts or the connected-account list.

**Source:** `integrations/discord/proxy.py` (`JoinRequest`, `decide`), `paths.py` (`WritePath`), `decision.py` (`JoinPolicy`, `Approvals`), `lookup.py` (`InviteLookup`, `InviteCache`, `LookupCap`, `GuildPreview`, `BackgroundResolver`), `registry.py` (the `Site`), `report.py`, `report_approve.py`, `kid_tile.py`, `kids_api.py`, `accounts.py`, `controller.py`, `admin.py`, `webapi.py`; the dashboard side in `spa/src/integrations/discord/`

**Related:** [Application setup](setup.md) · [Its tables](schema.md) · Design record · [Integration folders](../../../docs/architecture/integration-folders.md)

## At a glance

- **Optional and off by default.** While it is off, or on for nobody, nothing on the network differs from an install without the folder.
- **Per person.** A parent switches Discord control on for a child (the page's Children tab); it applies to all of that child's devices.
- **Only joins and previews are checked.** Joining a server by invite, joining from Discover, and previewing a server ("lurking") need the server to be approved for the child. Leaving is always allowed. Messages, channels, voice and DMs are never looked at.
- **Approvals are per person and by server id**, so a renamed server keeps its approvals and a new invite to an approved server works.
- **Chrome only.** Join control works in Chrome on a PC, and in Chrome on Android with **Desktop site** ticked. The Discord app refuses OptiGate's certificate and doesn't work on a checked device (capture D9).
- **A server the child is already in can't be blocked** (capture D14): opening it sends no request that names it. The admin page only shows those servers.
- **No account automation.** OptiGate never signs in as anyone. It uses Discord's public invite lookup, a bot only to name a server by its id, and, if the child connects their account, the official consent flow for the server list.

## The network

The registry entry (`registry.py`) is a `Site` for `discord.com`:

- On the devices of a switched-on person that OptiGate decrypts (SSL-Bump), `discord.com` is decrypted so the proxy can see which server a request is for.
- `ptb.` and `canary.discord.com`, Discord's test versions, are decrypted and checked the same way.
- On all their devices, Discord's old address (`config.OLD_HOSTS`: `discordapp.com` and its `www.`, `ptb.` and `canary.` names) is denied at DNS: its pages only lead to `discord.com`, but it still takes the same join requests, unchecked. `cdn.discordapp.com` stays open.
- On a switched-on person's devices OptiGate can't decrypt (not bump-eligible), **`discord.com` doesn't open at all** (`dns_rules.SiteRules`, design A4/Q11). The child's row says so, and "See why" names those devices.
- For everyone else nothing changes: `discord.com` is spliced, never decrypted.
- Schedules and categories apply to `discord.com` like any other site: they decide **when** Discord opens, the integration decides **which servers**.

## The join check (proxy.py)

`JoinRequest.classify(method, path)` sorts each decrypted `discord.com` request, by its address as Squid wrote it (`squid_helper.Field.raw`), which is what Discord is sent:

| Request | Kind | Decision |
|---|---|---|
| `POST /api/v<n>/invites/<code>` | invite join | The invite's server must be approved for the person |
| `PUT /api/v<n>/guilds/<id>/members/@me` | join from Discover; with `lurker=true` a preview | The server must be approved |
| `PUT /api/v<n>/guilds/<id>/requests/@me` | a membership application | The server must be approved |
| `POST /api/v<n>/oauth2/authorize` with `guilds.join` anywhere in its query | an app asking to add the child to servers | **Always refused** (`dc_app_can_join`): the app then joins from outside, where nothing is checked. The page itself opens, and other app sign-ins pass. Only what the address says is seen, never the request's body |
| `PUT .../guilds/<id>/members/@me` or `/requests/@me` whose id isn't 1 to 20 digits | unknown join route | **Always refused** (`dc_unknown_join_route`) |
| Any other `POST` or `PUT` under `/invites/` | unknown join route | **Always refused** (`dc_unknown_join_route`) |
| Any other `POST` or `PUT` whose path isn't plainly written (below), or that isn't a `Field` | unknown join route | **Always refused** (`dc_unknown_join_route`) |
| `GET /api/v<n>/invites/<code>` (the invite page asking which server) | invite page | Allowed; starts the box's own lookup in the background so the join is quick |
| `DELETE /api/v<n>/users/@me/guilds/<id>` (leave) and everything else | none | Allowed, not logged |

**Plainly written** (`paths.WritePath`). The check allows what it doesn't recognise, so an address could hide a join by its spelling: `POST /api/v9/x%3f/../invites/<code>` read as no join (K42 of internal #612). Whether Discord accepts such an address is unknown. A write's path, without its query, is refused for:

- a `.` or `..` segment, plain or encoded, also one followed by `;`
- an encoded letter, digit, space, control character, `/`, `?`, `#`, `\`, `.`, `;` or `%`, so also anything encoded twice
- a `%` that encodes nothing, or encoded bytes that aren't UTF-8 (an overlong `/`)
- a double slash, or a plain `#` or `\`

Emoji in a reaction's path are encoded and stay allowed, with `%40me` and `%3A`; the keycap "#" emoji, whose `%23` the list refuses, is let through in a whole reaction path only. `members/%40me` is read as `members/@me`. A write's query never counts. The logged path stops before the first refused thing and before any invite code. A read is never refused; only a plainly written invite page starts a lookup. Writes other than `POST` and `PUT` aren't checked, and capitals (`/API/`) aren't matched as a join: neither is known to join anything (Discord answers 404 to capitals). Accepted: a plain `;` in a write's path isn't refused, so if Discord ignored what follows one, a hand-made request could join unchecked; whether it does is unknown.

The invite's server comes from Discord's public `GET /api/v10/invites/<code>?with_expiration=true` (no login). The answer is cached until the invite expires, at most a day; an unknown code for 10 minutes. The box makes at most 30 lookups in any 10 minutes (`dc_lookups`) and waits at most 3 seconds; environment proxies are ignored and redirects refused. A lookup that fails refuses the join (`dc_lookup_failed`): the check fails closed.

Each checked join or preview is logged in the Report with one reason:

| Reason | Meaning | Approve offered |
|---|---|---|
| `dc_server_approved` | Approved for this person | (allowed) |
| `dc_server_not_approved` | A join of a server not approved for the person | Yes |
| `dc_preview_not_approved` | A preview of a server not approved for the person | Yes |
| `dc_invite_unknown` | Discord doesn't know the invite, or it isn't a server's | No |
| `dc_lookup_failed` | Discord couldn't be asked in time | No |
| `dc_unknown_join_route` | A join route OptiGate doesn't know, or a write not plainly written | No |
| `dc_app_can_join` | An app asked to be able to add the child to servers | No |

Invite codes are masked in the log (the first 2 characters and "…"). The server's id is the row's `series_id`, its name `series_name`; shared code never reads those as a show (`report.FOLDER_REASONS`).

## Approving

- **Paste an invite** on the admin page (Add a server) to approve its server for chosen people before a child tries it.
- **From the Report:** Approve on a refused join or preview (`report_approve.py`). "For this person" approves it for the row's person; "for everyone" for every person Discord is switched on for. A device or a group has no Discord approval.
- **A kid's request** (below): the Report's own request mark on the refused join's row. The admin page's Waiting tab lists the same asks (`admin.KidAsks`); Approve or Decline there is the Report's Approve or Dismiss, so an answer in either place answers both.
- **From the servers a child is already in** (below): Approve on one that isn't approved.
- A server known only by its id is named with the bot token (Discord's guild preview), if one is set; otherwise it shows as "Server &lt;id&gt;".
- **Change who** sets exactly who a server is approved for; nobody ticked removes the approval. Removing an approval never takes anyone out of a server: it stops new joins and previews.
- Approving never joins for the child: they try the invite again.

## The Kids Dashboard

- **The tile** (`kid_tile.py`): "Servers a parent has said yes to: N", and the note to use Discord in Chrome (Desktop site on a phone).
- **Recently blocked:** a refused join or preview is listed by the server's name ("A Discord server" without one) with **Ask a parent**, until it is approved for the child or Discord is switched off for them. Refusals with nothing to approve (an unknown invite, a failed lookup, an unknown route) are not listed. The ask is the Report's own request mark.
- **Your requests:** an approved Discord request says "Try the invite again".
- **Connect Discord** (`kids_api.py`, `ConnectCard.tsx`): below.

## Servers a child is already in

Optional; needs the Client ID and secret ([setup](setup.md)).

1. The child taps **Connect Discord** on the Kids Dashboard, on their own device. The box sends the browser to Discord's consent screen for `identify` (which account) and `guilds` (the servers it is in) only. The `state` is random, stored hashed, used once, good for 10 minutes and only on the device that started it; a device has at most 5 connects on their way.
2. Discord sends the browser back to `https://<kids origin>/kids/api/v1/discord/connected`. The box exchanges the code itself, refuses a grant missing either scope, names the account and reads its servers at once. The child sees how it ended (`?discord=connected` and so on); the code and the state are never in a redirect or a log.
3. The refresh token is kept **encrypted** per person (`dc_accounts`), never in a backup or an API answer.
4. **Once a day** (`controller.py`, `AccountCheck`) the box reads each switched-on person's list again: servers joined, and left (`gone_since`). Discord's new refresh token is kept before anything else. A token Discord refuses marks the account **reconnect needed**; the child connects again. Discord unreachable: tried again at a later tick.
5. The child's row in the admin page's Children tab shows (Change; "Their servers" while Discord is off for them): in and approved, in but not approved (**Approve**), and left. Nothing is approved or removed on its own.
6. **Disconnect** revokes the token at Discord and forgets the account and its servers. If Discord can't confirm, the box forgets it anyway and says so; the child can also remove the application under Authorized Apps in Discord's settings.

The list sees only the account that was connected. Join control doesn't depend on it: it works per device, whatever account the child signs in with.

## The admin page (Integrations > Discord)

`DiscordPage.tsx` fills in the layout every integration's page shares ([pages.md](../../../docs/frontend/pages.md#all-integrations-and-the-shared-page-layout)):

- **Add a server** (`AddForm.tsx`): paste an invite, tick who it is for.
- **Waiting** (`Requests.tsx`).
- **Servers** (`Servers.tsx`): each approved one and who it is for. Behind Change: who, and Remove.
- **Children** (`Children.tsx`, `Account.tsx`): the switch, which of their devices aren't ready, their Discord account and the servers it is in.
- **Setup** (`Setup.tsx`): what turning it on does, the Client ID and secret, the redirect address to enter at Discord, the bot token, and Turn on or Turn off.

API: `GET/PUT/POST/DELETE /api/v1/integrations/discord/...` (`webapi.py`). Every write may be made from an admin phone away from home (`REMOTE_OK`). No answer carries the secret, the bot token or a child's token.

## Where to change things

| Task | Start here | Also update |
|---|---|---|
| A new join route Discord adds | `proxy.py` `JoinRequest.classify` | `test_discord_proxy.py`; the table above; re-run the capture harness (design "Threats") |
| What counts as plainly written | `paths.py` `WritePath` | `test_discord_proxy.py`'s variants and `ORDINARY`; the list above |
| A new reason | `decision.py`, `report.py` | `text.json` `report`; `report_approve.py` if it can be approved; `test_discord_report.py` |
| The lookup's cache, cap or timeout | `config.py` | `test_discord_lookup.py`; this doc |
| What the connect asks Discord for | `config.py` `OAUTH_SCOPES`, `accounts.py` | `test_discord_accounts.py`; [setup](setup.md); the design record |
| How often the server list is read | `config.py` `CHECK_EVERY`, `controller.py` | `test_discord_accounts.py` |
| Kids Dashboard wording | `spa/src/integrations/discord/text.json` `kids` | `KidsDashboard.test.tsx` |
