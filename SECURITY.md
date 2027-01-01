# Security policy

OptiGate sits between a household's devices and the internet and holds a
certificate authority, so security reports are taken seriously.

## Reporting a vulnerability

Please **don't open a public issue** for a security problem. Report it
privately through GitHub instead: on this repository's **Security** tab,
choose **Report a vulnerability**. Include what you found, how to
reproduce it, and what an attacker could do with it.

You'll get an acknowledgement as soon as possible. A fix is released
before the details are made public, and you'll be credited unless you'd
rather not be.

## Supported versions

Only the latest release receives security fixes.

## Scope

In scope: the code in this repository (the containers, the dashboard and
its API, the Kids Dashboard and Watch page, the interception daemons,
OptiGate's DNS App inside Technitium, the integrations and the setup
script).

Out of scope: vulnerabilities in Squid, HAProxy, Technitium DNS Server or other
upstream software (please report those to their projects), and attacks
that need administrator access to the OptiGate box itself.

The [security overview](docs/security/overview.md) describes the threat
model and the trade-offs OptiGate accepts on purpose.
