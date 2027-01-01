# OptiGate DNS plugin

The Technitium DNS Server app that enforces OptiGate's DNS policy (`policy.json`). Reference: [docs/backend/dns-plugin.md](../docs/backend/dns-plugin.md).

**Licence:** this folder, and only this folder, is licensed under the GNU General Public License v3.0 ([LICENSE](LICENSE)). The rest of the repository is not covered by it; it talks to the plugin only through files.

```bash
dotnet test dns-plugin/OptiGate.Dns.sln -c Release
```
