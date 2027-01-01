# Discord integration

The server side of OptiGate's Discord integration: a parent
approves which Discord servers a child may join or preview. Messages,
channels and voice are not controlled. Its screens are in
`spa/src/integrations/discord/`.

- [What it does](docs/features.md): the join check, the network rules,
  the Report, the Kids Dashboard, the servers a child is already in, the
  admin page, and where each part lives.
- [Application setup](docs/setup.md): registering a Discord application,
  its redirect address and bot, and giving OptiGate the Client ID, secret
  and bot token.
- [Tables](docs/schema.md): the `dc_*` tables and settings, backups and
  retention.
- Design record: the decisions
  and the reasons for them.
