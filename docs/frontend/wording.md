# Wording in the admin app

What the dashboard calls things, for anyone who writes or changes text a parent reads. Read it before adding text to `spa/src/i18n/locales/en/`. The pages move to these words as each is redesigned; a page not redesigned yet may still use the old ones.

## Rules

- Say what it does for the family, not how the box does it. The how belongs in `docs/`.
- One idea in a sentence. One short line under a card's title; anything longer goes behind a link or is left out.
- A button says what happens: "Pause Ava", not "Submit".
- An error says what happened, then what to do.
- "Child" for the person, "device" for the thing, "site" for an address. Use the child's or the device's own name when there is one.
- No date, issue number or history ("live-verified", "legacy") on screen.

## Words

| Not on screen | Say | Notes |
|---|---|---|
| user, kid (as a label) | child | The sign-in name is the "sign-in name" |
| domain, hostname, pattern | site | "Pattern" stays where a parent types one (`*.example.com`) |
| splice, host-only | checked by name | OptiGate sees the site's name, not the page |
| bump, SSL-Bump, decrypt mode | checked by page | OptiGate reads the page's address, which needs the certificate on the device |
| CA certificate | OptiGate's certificate | |
| quarantined, `quarantined_at` | no internet | Say why: paused, bedtime, waiting for approval |
| captive portal | sign-in page | |
| full lockout | no internet | The schedule's effect |
| override, shift mode | use another schedule | What is on then is "on a different schedule for now" |
| ignored, Ignore mode | not filtered | The button is "Don't filter it" |
| bypass login, skip login | go online without signing in | |
| SSL-Bump, as a device's setting | single pages and shows | |
| unassigned | no one's | "The whole house" when a parent picks it |
| admin phone | your own phone | |
| DNS-pinned, pinning | apps that skip OptiGate's checks | |
| safe-search exemption | safe search off | |
| Per-user/group/device | who it applies to, by name | "Ava and 2 devices", never the word "scoped" |
| regex | advanced pattern | Only on the advanced page |
| ntfy | phone alerts | The app's name stays where a parent must install it |

System pages (Health, logs, network settings) may name a part of the box, such as Squid, nftables or the DNS server, when the parent needs the name to search for help. The plain sentence comes first.
