# Integration folders

Each folder here, `integrations/<name>/`, holds the server side of one
integration: everything specific to that service. Shared code finds the
folders that are present and never names one, so a copy of OptiGate
without a folder behaves as if that integration never existed. Its admin
pages and Watch section live in `spa/src/integrations/<name>/`.

See [Integration folders](../docs/architecture/integration-folders.md)
for the parts a folder can have and what picks each one up.

This README keeps the directory present: every image copies
`integrations/` whole, and Docker refuses to copy a missing directory.
