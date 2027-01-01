# Backup secrets and encryption

How a configuration backup protects the secrets it carries: the two kinds of backup, what is encrypted and how, what a restore does with each kind, the file format, and how to open a backup's secrets without OptiGate.

**Source:** `common/secret_envelope.py` (the encrypted envelope), `common/backup.py` (`HASHED_SETTINGS`, `ENCRYPTED_SETTINGS`, `export_config()`, `export_secrets()`, `restore_config()`, `has_unprotected_secrets()`), `dashboard/services/settings_backup.py` (`BackupExport.zip()`, `BackupAudit.downloaded()`), `dashboard/services/settings_restore.py` (`BackupRestore.restore()`), `dashboard/services/settings_accounts.py` (`AdminLogin.password_matches()`), `dashboard/webapi/settings.py` (`settings_backup`, `_confirm_admin_password()`), `spa/src/pages/settings/DataCards.tsx` (`BackupDownloadCard`, `BackupRestoreCards`), `docs/security/decrypt_backup.py` (stand-alone reader).

## Key facts

- `config.json` in a backup never holds a secret someone could use. It holds configuration, one-way password hashes, and a note of which secrets exist.
- A **full backup** adds `secrets.enc`: the stored secrets (the YouTube API key, the alert keys, ...) and the CA certificate with its private key, encrypted with a passphrase chosen when the backup is made. OptiGate never stores the passphrase. A lost passphrase means those secrets cannot be recovered.
- A **configuration-only backup** has no secrets. Restoring it keeps the CA and the stored secrets the install already has; on new hardware that means none of them, so see what has to be set up again below.
- Every backup download asks for the admin password again, is a `POST` (CSRF-checked, nothing in a URL), is sent with `Cache-Control: no-store`, and writes an Events row.
- Encryption is AES-256-GCM with a key derived from the passphrase by Argon2id (scrypt when the installed `cryptography` has no Argon2id). A wrong passphrase or any change to the file restores nothing.
- Backups made before format version 7 (OptiGate 1.0.x) hold their secrets in plain text. They still restore, with a warning. Delete them wherever they were saved once a new backup exists.

## How each secret is handled

Every setting in `SETTINGS_ALLOWLIST` is one of three kinds.

| Kind | Where it is declared | In `config.json` | In `secrets.enc` (full backup) | Examples |
|---|---|---|---|---|
| Plain | not listed (the default) | yes | no | `local_network`, `yt_enabled`, `block_page_mode` |
| Hashed | `HASHED_SETTINGS` | yes (the hash) | no | `admin_password_hash`; `users.password_hash` is the same kind |
| Encrypted | `ENCRYPTED_SETTINGS` | never | yes | `yt_api_key`, `kids_alerts_vapid_key`, `tunnel_box_key`, `ntfy_topic`, `ntfy_token`, `ddns_token`, and each integration folder's `ENCRYPTED_SETTINGS` |

- A **hash** suits a secret OptiGate only checks (a login). It stays in the readable part so a restore keeps the logins working. A stolen hash can still be guessed at offline, which is one reason the file stays private.
- A secret OptiGate must **present** to another service (Google, ntfy, deSEC) cannot be hashed, so it is encrypted or left out.
- An integration's client ID is not secret by itself, but it is half of one credential. It travels with its secret so a configuration-only restore cannot break a working connection.
- Each **managed phone's parent-code secret** is a column, not a setting. `export_secrets()` adds it to `secrets.enc` as `managed_parent_secret:<device id>`; a restore seals it again under the new install's key for that phone (`common/parent_secrets.py`). The config's `managed_devices` rows never carry it, so a configuration-only restore leaves the phones without a code to show.
- The **CA private key** is a file, not a setting. `BackupExport.zip()` puts the certificate and the key in `secrets.enc`.
- Never exported at all: everything in `EXCLUDED_SETTINGS` (for example `secret_key`) and `EXCLUDED_TABLES` (for example `admin_sessions`).

`tests/test_backup.py::test_every_credential_setting_declares_how_a_backup_protects_it` fails when an allowlisted setting whose name looks like a credential (`password`, `secret`, `token`, `api_key`, `key`, ...) is in neither list. A future integration's key therefore cannot reach a backup without a decision.

## The two kinds of backup

| | Full backup | Configuration only |
|---|---|---|
| File name | `optigate-backup-<UTC stamp>.zip` | `optigate-config-only-<UTC stamp>.zip` |
| Members | `config.json`, `secrets.enc` | `config.json` |
| Needs | a passphrase of at least 12 characters, and the admin password | the admin password |
| `config.json` `secrets` note | `{"included": true, "names": [...]}` | `{"included": false, "names": [...]}` |
| Restore on the same install | everything comes back | this install's CA and stored secrets are kept |
| Restore on new hardware | nothing to re-enter; devices keep trusting the same CA, and phones keep their tunnels | everything below, again |

`names` lists which secrets the install had (`ntfy_token`, `yt_api_key`, `ca_key`, ...), never their values.

A configuration-only restore on new hardware loses every encrypted secret, and each one costs something to replace:

| Lost | What to do |
|---|---|
| The CA pair | the new install makes its own; every SSL-Bump device must trust it |
| `yt_api_key` | enter the YouTube key again |
| `tunnel_box_key` | the box gets a new tunnel key, and every tunnel names the old one: each phone protected away from home, admin phones included, needs a new QR code, and each managed phone must be enrolled again |
| `ntfy_topic`, `ntfy_token` | set up the parents' alerts again; `ntfy_server` comes back, but nothing reaches the old topic |
| `ddns_token` | enter the deSEC token again, or the endpoint's name stops following the home address |
| `kids_alerts_vapid_key` | a new signing key: each child's device turns alerts on again |
| Each managed phone's parent-code secret | the phones have no code to show until they are enrolled again |
| An integration folder's `ENCRYPTED_SETTINGS` | connect that integration again |

Use a full backup to move to new hardware.

## Making a backup

System > Settings > Backup in the admin app (`/app/system?tab=settings#backup`), which calls `POST /api/v1/settings/backup` with `{"kind": "full" | "config", "admin_password": "...", "passphrase": "..."}`.

1. `_confirm_admin_password()` checks the admin password against `admin_password_hash`. A wrong one answers `403 settings.backup.wrong_password` (field `admin_password`), counts against the same per-address limiter as the login page (5 failures in 60 seconds, then `429 auth.rate_limited`), and writes an Events row with source `backup`. The status is 403, not 401, because the session is still valid.
2. `BackupExport.zip()` refuses a full backup whose passphrase is shorter than `BACKUP_PASSPHRASE_MIN_LENGTH` (12): `400 settings.backup.passphrase_short`.
3. The zip is returned with `Cache-Control: no-store`; `BackupAudit.downloaded()` writes "Backup downloaded by <admin> from <address> (<kind>)" to Events.

The page asks for the passphrase twice, refuses one equal to the admin password, and clears both fields after the download. The classic interface's old link (`GET /settings/backup/download`) was removed with it; no route hands out a backup on a plain `GET`.

## Restoring

`POST /api/v1/settings/backup/restore` (multipart: `backup_file`, optional `passphrase`, and `preview_token`) calls `BackupRestore.restore()`.

The API restore is the second of two steps. `POST /api/v1/settings/backup/restore/preview` takes the same file and passphrase, opens the envelope, and answers with the integration switches the restore would flip and a token; it writes nothing. The refusals in the table below happen at that first step, so a wrong passphrase is reported before the admin is asked to agree to anything.

| The file has | What happens | Notice follow-up |
|---|---|---|
| `secrets.enc` | Decrypted first. No passphrase: `settings.restore.passphrase_required`. Wrong passphrase or a changed file: `settings.restore.wrong_passphrase`. Unreadable: `settings.restore.secrets_unreadable`. In each case nothing is restored, not even the plain part. Otherwise the configuration, the secrets and the CA pair are restored. | the usual CA and credential follow-ups |
| no `secrets.enc`, format 7 or later | Configuration restored; `ENCRYPTED_SETTINGS` and the CA are left as they are. | `settings.restore.no_secrets`; plus `settings.restore.youtube_key_missing` when YouTube is on and the install has no key |
| format 6 or earlier (a plain `yt_api_key` in `config.json`, or a plain `ca_key.pem`; an old AdGuard login in it is ignored) | Restored as before. | `settings.restore.unprotected` (warning): make a new backup and delete this file |

Every restore, whatever the format, also adds `settings.restore.categories_downloading` (warning) when any category downloads its list: a backup carries only the domains added by hand, so the restore empties every downloaded list and asks the controller to download them again within about a minute (`category_fetch.request_sync()`). Sites on those lists aren't blocked until that finishes; System → Interception's Category lists card shows it and names any list still empty, and a failed download is on the Events page (source `category_fetch`).

From format 7 on, an `ENCRYPTED_SETTINGS` value written into `config.json` by hand is ignored; only the decrypted envelope can supply one. The CA pair from the envelope is validated exactly like an uploaded pair.

## The `secrets.enc` format

```
OPTIGATE-SECRETS\n                      magic, 17 bytes
{"cipher":"AES-256-GCM",...}\n          header: one line of JSON
<12 bytes>                               nonce
<ciphertext><16-byte tag>                AES-256-GCM
```

Header fields:

| Field | Meaning |
|---|---|
| `v` | envelope version, `1` |
| `cipher` | `AES-256-GCM` |
| `kdf` | `argon2id` or `scrypt` |
| `memory_kib`, `iterations`, `lanes` | Argon2id settings; written as 65536 (64 MiB), 3, 4 (RFC 9106's second recommended setting) |
| `n`, `r`, `p` | scrypt settings; written as 131072, 8, 1 (about 128 MB) |
| `salt` | 16 random bytes, base64 |

- **Key:** the passphrase is normalised to Unicode NFKC and UTF-8 encoded, then run through the named function with the salt to give 32 bytes.
- **Associated data:** the magic plus the header line, byte for byte, so changing a setting or the salt fails authentication like a wrong passphrase does.
- **Plaintext:** JSON, `{"settings": {"yt_api_key": ..., "ntfy_token": ...}, "ca_cert_pem": "...", "ca_key_pem": "..."}`. Keys the install did not have are absent.
- A fresh salt and nonce are generated for every backup.
- When opening a file, the header's settings are bounded before any work is done (Argon2id at most 256 MiB and 16 passes; scrypt at most 256 MiB), so a crafted upload cannot exhaust the dashboard's memory.

Raising the settings later means changing `ARGON2ID` or `SCRYPT` in `common/secret_envelope.py`; old files keep opening because each file names its own.

## Opening a backup without OptiGate

`docs/security/decrypt_backup.py` shares no code with OptiGate and needs only Python and `cryptography`:

```bash
pip install "cryptography>=44"
```

```bash
python docs/security/decrypt_backup.py optigate-backup-20261009T120000Z.zip --out secrets.json
```

It asks for the passphrase and writes the decrypted JSON. The output is as sensitive as the secrets: delete it afterwards. `tests/test_secret_envelope.py` runs this script against envelopes the product code wrote, for both key-derivation functions.

## The dependency

`cryptography` (pyca): 51.0.1, pinned by hash, in `dashboard/requirements.txt`, `controller/requirements.txt` and `requirements-dev.txt`. The proxy image uses Debian's `python3-cryptography`.

- Python's standard library has no authenticated cipher.
- It is maintained by pyca and ships prebuilt wheels, so no C compiler is needed.
- 44.0 is the first release with Argon2id, so envelopes need at least that; the dashboard's alerts (`py-vapid`) need 46.0.
- It is imported inside `secret_envelope.py`'s functions. The module sits in `common/`, which is otherwise standard-library only. Only the dashboard seals and opens envelopes; the controller and proxy images have the package for `common/stored_secrets.py` (the proxy through Debian's `python3-cryptography`, an older release without Argon2id, which it does not need).

## What this does not cover

Handled elsewhere: the live copies of the stored secrets are encrypted in the database, and the first-run passwords are removed from `.env` ([Stored secrets and first-run passwords](stored-secrets.md)). What remains:

- The CA private key is a plain file on the box (mode 0600), because Squid has to read it.
- A backup holds the real values (inside `secrets.enc`), not the form the database stores them in: a backup's protection is its passphrase, not the install's key file.
- Backups made before format version 7 (OptiGate 1.0.x) are unprotected wherever they were saved. Delete them, and consider replacing the YouTube API key and AdGuard account they contain.
- Password hashes in `config.json` can be attacked offline by someone who gets the file.
- Someone who knows the admin password and has a signed-in session can still take a backup; the re-confirmation protects an unattended session, not a stolen password.

## Tests

| Test | Covers |
|---|---|
| `tests/test_secret_envelope.py` | round trips for both key-derivation functions, defaults, fresh salt and nonce, wrong passphrase, tamper detection (nonce, ciphertext, tag, header), malformed files, header bounds, Unicode normalisation, the stand-alone script |
| `tests/test_backup.py` (section "secrets") | classification of credential settings, no secret in `export_config()`, `export_secrets()`, restore with and without secrets, a smuggled secret is ignored, format 6 compatibility |
| `tests/test_api_settings.py` | no plain secret anywhere in either kind of zip, the admin-password check and its rate limit, Events rows, restore with a right, wrong and missing passphrase, a changed envelope, a configuration-only restore, the unprotected-backup warning |
| `tests/test_classic_redirects.py` | the classic download link and restore form are gone |
| `spa/src/pages/settings/SettingsTab.test.tsx`, `spa/e2e/settings.spec.ts` | the form's checks, what is sent, field errors, download then restore in a real browser |
