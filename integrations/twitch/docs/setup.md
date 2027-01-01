# Twitch application setup

How an admin registers a Twitch application, gets its Client ID and secret, and gives them to OptiGate, plus what OptiGate does with them. The dashboard has the same steps on its own page, Integrations > Twitch > "How to get a Client ID and secret" (`/app/integrations/twitch/setup`, `TwitchSetupHelpPage.tsx`); keep the two in step. Read it when setting up the Twitch integration or when changing anything about the credentials or their check.

**Source:** `integrations/twitch/admin.py` (`set_credentials`, `check_connection`, `remove_credentials`, `set_enabled`), `integrations/twitch/helix.py` (`HelixClient`: the token, the rate limit, the call log), `integrations/twitch/config.py` (setting keys), `integrations/twitch/backup.py`, `integrations/twitch/webapi.py`; the dashboard side in `spa/src/integrations/twitch/CredentialsForm.tsx`, `Setup.tsx`, `TwitchSetupHelpPage.tsx` and the `setup.*`, `setup_help.*`, `settings.*` and `server.twitch.credentials.*` strings in `spa/src/integrations/twitch/text.json`

**Related:** [What the integration does](features.md) · [Its tables](schema.md) · Design record

## At a glance

- The Client ID and secret are only needed once the optional Twitch integration is turned on; it can't be turned on without them (`twitch.enable.needs_credentials`).
- They come from an **application** registered in Twitch's developer console. OptiGate uses them to get an **app access token** (Twitch's client credentials flow): public data only. OptiGate never signs in as anyone and never asks a child or a parent to connect a Twitch account.
- It is free. Use a parent's Twitch account with **two-factor authentication** turned on (Twitch requires it to register an application).
- The dashboard is the **only** way OptiGate gets them: Integrations > Twitch > Setup > Twitch app details, whether the integration is on or off. No `.env` entry, no file, no command-line setting.
- Saving runs `PUT /api/v1/integrations/twitch/credentials` (`admin.set_credentials()`): a format check, then one token request to check the pair with Twitch.
- The secret is stored **encrypted** (`tw_client_secret`, `common/stored_secrets.py`), never sent back to a browser, never in a URL, a log line or an error. The Client ID is stored as typed (`tw_client_id`): it is a public identifier, sent with every call to Twitch. A full backup still carries both only inside its passphrase-encrypted `secrets.enc`; the token is never backed up (OptiGate gets a new one).
- **Playing a stream or a past broadcast never uses them.** The live check of approved channels, approving, the daily refreshes (past broadcasts among them) and kids' searches do.
- Twitch has no daily quota. Its limit is a per-minute bucket (800 points a minute for an app token at the time of writing; one point a call). The live check costs two calls per 100 approved channels a minute (streams, then the channels' labels).

## What the credentials are used for

| OptiGate does this | When | Purpose recorded (`tw_api_calls.purpose`) |
|---|---|---|
| Gets an app access token | On Save and check and Test connection (`setup`); otherwise when a call needs one and the stored token is missing or refused (that call's purpose) | `setup`, or the call's |
| Looks up a channel you paste | When you approve or block a channel on Integrations > Twitch | `approval` |
| Searches categories | When you add a category to the block list | `approval` |
| Checks which approved channels are live, with their category and labels | Every minute (`tw_poll_seconds`, default 60) while the integration is on and someone is switched on | `poll` |
| Re-reads Twitch's label names, and approved channels' names and pictures | Once a day | `refresh` |
| Reads each approved channel's newest past broadcasts, and looks up the approved ones by id to see whether Twitch still has them | Once a day per channel (`broadcasts.py` `REFRESH_EVERY`) | `refresh` |
| The same read, on demand | When a parent opens a channel's Past broadcasts panel or presses Refresh now | `approval` |
| Searches channels, then reads the results' labels | When a child searches from the Watch page and search is on for them | `search` |

If the credentials are removed or Twitch can't be reached, the live state goes stale within `tw_state_max_age_seconds` (default 300) and **every stream is refused** until it is fresh again: the integration fails closed.

## Before you start

- Use a **parent's Twitch account**. A new account works; verify its email address first.
- Turn on **two-factor authentication** for it: twitch.tv > Settings > Security and Privacy, under Security.
- Allow about ten minutes.
- These steps follow Twitch's own [Registering your app](https://dev.twitch.tv/docs/authentication/register-app/), as checked on 24 October 2026. If a label doesn't match what you see, Twitch may have renamed it; that page is the reference.

## Setup steps

### Step 1: register the application

1. Open the [Twitch developer console](https://dev.twitch.tv/console) and log in with the parent's account. If it says two-factor authentication is needed, turn it on (above) and refresh the page.
2. Open the **Applications** tab and choose **Register Your Application**.
3. **Name:** something unique among all Twitch applications, for example `OptiGate` followed by your family name or a few letters. Nobody else sees it: OptiGate never asks anyone to connect their Twitch account.
4. **OAuth Redirect URLs:** Twitch requires one, but OptiGate never uses it. Enter `http://localhost` and choose **Add**.
5. **Category:** choose **Website Integration**.
6. **Client Type**, if the form shows it: choose **Confidential**. OptiGate keeps the secret on the server, and a public client can't get an app access token.
7. Tick **I'm not a robot** and choose **Create**.

### Step 2: copy the Client ID and create a secret

1. Back on the **Applications** tab, find the application under **Developer Applications** and choose **Manage**.
2. Copy the **Client ID**.
3. Choose **New Secret** and copy the **Client Secret**. Twitch shows it once; if you lose it, make a new one. Making a new secret cancels the old one, so OptiGate stops getting tokens until you paste the new one (step 3).

Both are letters and digits, 20 to 64 characters (`_CREDENTIAL` in `admin.py`); Twitch's are 30 today.

### Step 3: give them to OptiGate

1. In the OptiGate dashboard, go to **Integrations > Twitch** (`/app/integrations/twitch`).
2. In **Setup**, choose **Change** beside "Twitch app details", paste the **Client ID** and **Client secret** and choose **Save and check**.
3. OptiGate asks Twitch for a token and shows one of the messages below. "Client ID and secret saved and checked" means they are ready. Both fields empty themselves; the row then says "Saved, and working".
4. Choose **Turn on** beside "Turn on Twitch approvals", then turn it on for each child who should use it (Children), choose the labels each may watch, and approve channels. See [What the integration does](features.md).

## Messages after saving

| Message (`code`) | Meaning | Saved? |
|---|---|---|
| "Client ID and secret saved and checked." (`twitch.credentials.saved`) | Twitch issued a token | Yes |
| "Saved. Twitch couldn't be reached to check them; use Test connection in a minute." (`twitch.credentials.saved_unchecked`) | No answer from Twitch (no internet, a timeout) | Yes, unchecked |
| "Twitch rejected the Client ID or secret. Check both in Twitch's developer console." (`twitch.credentials.rejected`) | Twitch refused the pair | No; the previous pair, if any, is put back |
| "That doesn't look like a Twitch Client ID." / "...Client secret." (`twitch.credentials.bad_client_id`, `bad_secret`) | Not 20 to 64 letters and digits; surrounding spaces are trimmed first | No, and nothing is sent to Twitch |
| "The secret can't be stored safely on this install right now, so it wasn't saved..." (`twitch.credentials.cannot_store`) | The encryption key for stored secrets isn't available; the dashboard container's log says why | No; never stored readable instead |
| "Twitch's rate limit is reached. Try again after ..." (`twitch.rate_limited`) | Twitch's per-minute bucket is empty | No |

**Test connection** (`POST .../credentials/test`, `admin.check_connection()`) asks for a fresh token with the stored pair: "Twitch accepted the Client ID and secret." (`twitch.credentials.ok`), or the same rejected, unreachable or rate-limit messages.

## If the pair is rejected

| Cause | Fix |
|---|---|
| A new secret was made in the console after this one was copied | Step 2: make a new secret and paste the pair again |
| The Client ID is from a different application | Copy both from the same application's **Manage** page |
| A space or a character was lost in copying | Paste again; OptiGate trims surrounding spaces only |
| The application was deleted in the console | Step 1 again |

## Replacing and removing

- **Replace (rotate):** make a new secret in the console, then paste the Client ID and the new secret under Integrations > Twitch > Setup > Twitch app details. The integration stays on; if Twitch rejects the new pair, the old one stays.
- **Remove:** "Remove" in the same place clears both and asks Twitch to revoke the token. While the integration is on, nothing plays until a new pair is pasted (`twitch.credentials.removed_while_on`); approvals and settings are kept.
- To stop OptiGate's access from Twitch's side, delete the application in the developer console. OptiGate then refuses every stream until a new pair is pasted.

## What a parent should know before turning it on

- Every stream is checked against Twitch's own **content classification labels** and your category block list before it plays. Labels are set by streamers; a stream can be mislabelled. The summary and alert on the Twitch page show channels whose streams keep getting refused.
- **Chat:** the Watch page shows no chat, and Twitch's chat hosts are denied. A streamer can still **draw chat into the video picture** (an on-screen overlay); OptiGate can't remove that. Watch a channel yourself before approving it if that matters.
- A switched-on person's device needs **"Single pages and shows"** on and OptiGate's certificate; without them Twitch is blocked there and nothing plays.
- twitch.tv is blocked in the browser for switched-on people: they watch only on OptiGate's Watch page. Which hosts the Twitch apps need, and so whether DNS alone stops them, is checked on a real tablet before rollout (V4 in the plan); until then, don't rely on the apps being blocked.
