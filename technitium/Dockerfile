# OptiGate's Technitium DNS Server image (docs/server/technitium.md).

# ---- Stage 1: the pinned official image ---------------------------------
# The runtime base, and the source of the SDK DLLs the plugin is compiled
# against: compiling against the exact DLLs the server loads keeps the
# plugin's interface types the host's own. Builds outside the image get the
# same version's DLLs from dns-plugin/tools/fetch-technitium-refs.sh
# (tests/test_technitium_pins.py).
FROM technitium/dns-server:15.6.0@sha256:1045db38fd2f2e4d9578f9168b7eb4862575469ed0ffc79e03f36bdc772a93b5 AS technitium

# ---- Stage 2: build the OptiGate DNS plugin ------------------------------
# Pinned by digest (index digest taken 2026-10-07), like the dashboard's Node
# stage. Only the App project and what it references are copied. Tests run in
# CI (job dotnet), not here: they need tests/dns_contract/, which is outside
# the build context, and NuGet packages this stage never downloads.
FROM mcr.microsoft.com/dotnet/sdk:10.0@sha256:e70cdb7f80b0348f5cb85f19a8f670fca061f033d57eed12fa003d58b0e06317 AS plugin-build

COPY --from=technitium /opt/technitium/dns/DnsServerCore.ApplicationCommon.dll /opt/technitium/dns/TechnitiumLibrary.dll /opt/technitium/dns/TechnitiumLibrary.Net.dll /technitium-refs/

WORKDIR /src
COPY dns-plugin/global.json dns-plugin/Directory.Build.props dns-plugin/Directory.Packages.props ./
COPY dns-plugin/src ./src
# The plugin build id, taken before the build adds bin/ and obj/: a Technitium
# version built on the box runs only with a plugin built from this same
# source (docs/server/technitium.md, "Technitium versions").
# technitium/builder/Dockerfile computes it the same way.
COPY dns-plugin/tools/plugin-build-id.sh /tools/plugin-build-id.sh
RUN sh /tools/plugin-build-id.sh /src > /plugin-build-id
RUN dotnet publish src/OptiGate.Dns.App/OptiGate.Dns.App.csproj -c Release -o /out -p:TechnitiumRefs=/technitium-refs

# Technitium loads an app only from a flat folder with <assembly>.deps.json at
# its top, and installs a wrong layout "successfully" with no handlers; any
# host DLL shipped with the plugin (Technitium's, BouncyCastle) would replace
# the host's types. So the output must be exactly these six files.
RUN test "$(cd /out && LC_ALL=C ls | tr '\n' ' ')" = \
    "OptiGate.Dns.App.deps.json OptiGate.Dns.App.dll OptiGate.Dns.App.pdb OptiGate.Dns.Core.dll OptiGate.Dns.Core.pdb dnsApp.config " \
 || { echo "unexpected plugin layout:"; ls -la /out; exit 1; }

# ---- Stage 3: the runtime ------------------------------------------------
FROM technitium

# The Technitium version this image bundles (the FROM above), for the
# entrypoint's reports; tests/test_technitium_pins.py keeps it equal to that
# pin, technitium/versions.json and dns-plugin/tools/fetch-technitium-refs.sh.
ENV TECHNITIUM_BUNDLED_VERSION=15.6.0

# The published plugin; entrypoint.sh copies it into /etc/dns/apps/OptiGate
# before every start. .build-id names the source it was built from.
COPY --from=plugin-build /out /opt/optigate/dns-app
COPY --from=plugin-build /plugin-build-id /opt/optigate/dns-app/.build-id

# This image logs to the console (docker logs), but Technitium's log.config still names its standard
# folder, and the log manager's clean-up timer lists it about a minute after each start: without the
# folder that throws DirectoryNotFoundException into the log. An empty folder keeps the timer quiet.
RUN mkdir -p /var/log/technitium/dns

COPY technitium/entrypoint.sh /entrypoint.sh
COPY technitium/lib /opt/optigate/entrypoint-lib
RUN chmod 755 /entrypoint.sh && chmod 644 /opt/optigate/entrypoint-lib/*.sh
ENTRYPOINT ["/entrypoint.sh"]
