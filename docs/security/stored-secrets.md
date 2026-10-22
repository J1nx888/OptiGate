# Stored secrets and first-run passwords

How OptiGate keeps the credentials it has to hold (internal #176): the AdGuard API password and the YouTube API key are encrypted in the database, and the two passwords that `.env` needs for a first start are removed from it afterwards.

**Source:** `common/stored_secrets.py`, `common/yt_api.py` (`api_key()`), `dashboard/services/settings.py` (`encrypt_stored_secrets()`, `rehand_adguard_login_if_rejected()`, `leftover_first_run_passwords()`), `dashboard/dashboard.py` (`bootstrap_admin()`, `_switch_adguard_account_at_startup()`), `controller/main.py` (`main()`, `_resolve_adguard_credentials()`), `proxy/entrypoint.sh`, `setup.sh` (`first_run_stored`, `env_blank`), `docker-compose.yml` (`optigate_secrets`).

## Key facts

- `settings.adguard_password` and `settings.yt_api_key` are stored as `enc:v1:<base64>`: AES-256-GCM, with the setting's name as associated data.
- The key is a file outside the database and its volume: `/secrets/stored-secrets.key` on the `optigate_secrets` volume, mode 0400, owned by the `proxy` user. A copy of the database, or of the whole `optigate_config` volume, does not expose the two secrets.
- Only `proxy`, `dashboard` and `controller` mount that volume. Each can create the key if it is missing; they always end up with the same one.
- Every read and write goes through `stored_secrets.get_secret()` / `set_secret()`. A test fails on a direct `get_setting()` / `set_setting()` of either key.
- A value that cannot be decrypted is treated as not set (the feature that needs it stops) and reported on the Events page. It is never sent anywhere as garbage.
- `DASHBOARD_PASSWORD` and `ADGUARD_PASSWORD` are read once, on the first start. `setup.sh` blanks them in `.env` once the dashboard confirms it has stored what it needs, then restarts the containers that held a copy.
- Limits: someone who can read both volumes, or run code in one of the three containers, has the key and the data. The CA private key is still a plain file (Squid has to read it), mode 0600.

## Where to change things

| To change | Edit | Also update |
|---|---|---|
| Add a secret that is stored encrypted | `SECRET_SETTINGS` in `common/stored_secrets.py`; read and write it only with `get_secret()` / `set_secret()` | `ENCRYPTED_SETTINGS` in `common/backup.py` (`tests/test_stored_secrets.py` compares the two); `FORBIDDEN` in `tests/test_api_no_secrets.py`; [the secrets inventory](overview.md#secrets-inventory) |
| Let another service read a stored secret | mount `optigate_secrets:/secrets` in `docker-compose.yml`; install `cryptography` in its image; create `/secrets` owned by uid 13, mode 700, in its Dockerfile | `test_every_image_that_reads_them_has_the_cipher_and_the_key_volume` |
| Move the key file | `OG_SECRETS_KEY_PATH` (default `stored_secrets.DEFAULT_KEY_PATH`) | [Deployment](../server/deployment.md) |
| Change which variables `setup.sh` removes | `first_run_stored` and the block after it in `setup.sh`; `FIRST_RUN_PASSWORD_VARIABLES` in `dashboard/services/settings.py` | `tests/test_setup_script.py`, `.env.example` |

## Encryption at rest

### Format

`enc:v1:` followed by base64 of a 12-byte random nonce, the ciphertext and the 16-byte tag. The associated data is `optigate-setting:<name>`, so the stored value of one setting does not decrypt in another setting's row.

An empty value is stored as an empty string and means "not set". A value without the `enc:v1:` prefix is plain text from before this change; it is read as it is and converted at the next start.

### The key file

- 32 random bytes, base64, one line.
- Created under a temporary name and hard-linked into place. The link fails if the name exists, so when several containers start together exactly one key is kept and all of them read it.
- A root process (the controller) hands the file to the directory's owner, so the dashboard and Squid's helpers (user `proxy`, uid 13) can read it.
- The proxy entrypoint creates it before Squid starts; the dashboard and controller create it only if the proxy has not yet.
- Reading a secret never creates a key. A missing key file with encrypted values in the database is an error, not a reason to make a new key.

### Reading and writing

| Function | Behaviour |
|---|---|
| `get_secret(conn, name, default="")` | the real value; `default` when not set or not decryptable (logged, and one Events row per ten minutes, source `stored_secrets`) |
| `set_secret(conn, name, value)` | stores it encrypted; raises `StoredSecretError` and stores nothing if it cannot; an unchanged value is not rewritten |
| `set_secret_if_absent(conn, name, value)` | first-run seeding; if it cannot encrypt, stores the value as it is and reports it, so a first start does not fail |
| `encrypt_stored(conn)` | converts values still in plain text; leaves them (reported) if it cannot |
| `decrypt_stored(conn)` | back to plain text, for a rollback |
| `status(conn)` | `not set`, `encrypted`, `plain text` or `unreadable` per secret; never a value |

Saving a YouTube key when it cannot be encrypted answers `500 youtube.api_key.cannot_store` and stores nothing. A backup restore that cannot encrypt its secrets fails as a whole (`RestoreError`).

### Who reads what

| Service | Secret | Where |
|---|---|---|
| dashboard | both | `services/settings.py`, `services/youtube.py`, `adguard_report_sync.py`, `yt_api.api_key()` |
| controller | both | `_resolve_adguard_credentials()`, `_current_adguard_credentials()`, `yt_sync` through `yt_api.api_key()` |
| proxy (Squid's `authz_helper.py`) | YouTube key | `yt_api.resolve_video()` on a cache miss |

The dashboard and controller images install `cryptography` with pip. The proxy image has no pip and uses Debian's `python3-cryptography`.

### Backups

A backup never contains this install's key or the `enc:v1:` form. `backup.export_secrets()` decrypts, and the dashboard seals the real values in the backup's own passphrase-encrypted file ([backup encryption](backup-encryption.md)). A restore encrypts them again under the key of the install it runs on.

## Upgrading an existing install

1. Rebuild `proxy`, `dashboard` and `controller` together. An older image reads `enc:v1:...` as if it were the password.
2. Compose creates the `optigate_secrets` volume on the next `up`.
3. Conversion of the existing plain values:
   - the dashboard converts them at its start, unless an interception controller is running (it may still be the old image);
   - the controller converts them at its own start.
4. Check the result:

```bash
docker compose exec dashboard python3 stored_secrets.py status
```

**Rolling back** to images from before this change: first put the values back in plain text, then roll back.

```bash
docker compose exec dashboard python3 stored_secrets.py decrypt
```

**Copying or moving an install by volume:** copy `optigate_secrets` along with `optigate_config`. Without the key file the two secrets are unreadable; they then show as "unreadable" in `status`, and saving the YouTube key again and restoring a full backup (or restarting the dashboard, which hands AdGuard a fresh login) recovers them. A dashboard backup and restore does not need the key file.

## First-run passwords

| Variable | Read by | When | Afterwards |
|---|---|---|---|
| `DASHBOARD_PASSWORD` | `bootstrap_admin()` | only while `admin_password_hash` is missing | the database holds a PBKDF2 hash |
| `ADGUARD_PASSWORD` | `adguard/entrypoint.sh`; `bootstrap_admin()` | AdGuard's first boot (no `AdGuardHome.yaml` yet); the dashboard while `adguard_password` is missing | AdGuard holds a bcrypt hash; the database holds the password encrypted |

`setup.sh`, after its end-state checks pass:

1. Asks the dashboard container what is stored (`first_run_stored`): `admin` when the hash exists; `adguard` when the encrypted AdGuard password exists and AdGuard has written its configuration.
2. Blanks each confirmed variable in `.env` and adds `FIRST_RUN_PASSWORDS_REMOVED='yes'`, which stops a later run from generating an AdGuard password again.
3. Runs `docker compose up -d`, which recreates the containers whose environment changed (`dashboard`, `adguard`), so `docker inspect` no longer shows the values. DNS pauses for a few seconds while AdGuard restarts.
4. If something is not confirmed yet, it keeps that variable and says to run `./setup.sh` again.

On an install made without `setup.sh`, blank both variables by hand after the first start and run `docker compose up -d`. Until then the dashboard logs a reminder at each start and writes one Events row a day (source `first_run_passwords`).

### If AdGuard is reset

A reset AdGuard (its configuration volume removed) makes up a login of its own, and there is no longer a copy in `.env` for it to reuse. At each dashboard start `rehand_adguard_login_if_rejected()` checks the stored login; if AdGuard answers 401, it hands AdGuard the stored login again through the same hand-off a backup restore uses, and AdGuard applies it within about 10 seconds. So after resetting AdGuard: restart the dashboard.

### A lost admin password

Delete the stored hash and restart the dashboard. With `DASHBOARD_PASSWORD` blank, a new password is generated and printed once to the dashboard's log; to choose one, set `DASHBOARD_PASSWORD` in `.env` first and blank it again afterwards.

## Why not secret files

Mounted secret files (instead of environment variables) were considered for `ADGUARD_PASSWORD`. Nothing reads either password after the first start, so there is no runtime secret left to mount; removing the values from `.env` and from the containers' environments covers the same exposure with less machinery.

## Tests

| Test | Covers |
|---|---|
| `tests/test_stored_secrets.py` | no readable value in the database file, round trips, values not movable between rows, conversion and rollback, a lost or damaged key fails closed, nothing stored when encryption is impossible, one key when several processes start together, the command line, no direct access to the settings, images and volume |
| `tests/test_api_settings.py` (last section) | start-up conversion and its wait for a running controller, the AdGuard re-hand on 401 only, leftover first-run passwords |
| `tests/test_api_youtube.py::test_a_key_that_cannot_be_encrypted_is_not_stored_readable` | the YouTube key is never stored readable as a fallback |
| `tests/test_setup_script.py` (first-run passwords) | removal only after confirmation and only when the checks passed, the restart, no regeneration on a later run |

## Gotchas

- **Rebuild the three Python images together.** A mixed set reads ciphertext as a password. No test; see "Upgrading an existing install".
- **The key volume is part of the install.** Deleting `optigate_secrets` (for example `docker compose down -v`) makes both secrets unreadable. `tests/test_stored_secrets.py::test_a_lost_or_replaced_key_fails_closed_and_says_so`
- **Never fall back to plain text on a save.** `set_secret()` raises instead. `tests/test_stored_secrets.py::test_a_secret_is_not_stored_at_all_when_it_cannot_be_encrypted`
- **`adguard_username` is not encrypted at rest** (it is not a secret), although it travels in the encrypted part of a backup. `tests/test_stored_secrets.py::test_the_same_secrets_are_encrypted_at_rest_and_in_backups`
