# technitium-builder (docs/server/technitium.md, "Technitium versions"):
# builds the Technitium releases the admin picks, and the OptiGate DNS App
# against each, into the optigate_technitium_versions volume. The same
# digest-pinned .NET SDK as technitium/Dockerfile's plugin-build stage, so
# both build the plugin alike.
FROM mcr.microsoft.com/dotnet/sdk:10.0@sha256:e70cdb7f80b0348f5cb85f19a8f670fca061f033d57eed12fa003d58b0e06317

# The SDK image (Ubuntu 24.04) carries all of these; a later digest that
# drops one fails here instead of at the first build.
RUN for tool in curl git tar gzip sha256sum setpriv find sort xargs awk paste timeout df install; do \
      command -v "$tool" > /dev/null || { echo "technitium-builder needs $tool" >&2; exit 1; }; \
    done

# The plugin's inputs, as technitium/Dockerfile's plugin-build stage copies
# them, and the id they make (dns-plugin/tools/plugin-build-id.sh).
COPY dns-plugin/global.json dns-plugin/Directory.Build.props dns-plugin/Directory.Packages.props /opt/builder/plugin/
COPY dns-plugin/src /opt/builder/plugin/src
COPY dns-plugin/tools/plugin-build-id.sh /opt/builder/plugin-build-id.sh
RUN sh /opt/builder/plugin-build-id.sh /opt/builder/plugin > /opt/builder/plugin-build-id

COPY technitium/versions.json /opt/builder/versions.json
COPY technitium/builder/build-loop.sh technitium/builder/build-version.sh /opt/builder/
RUN chmod 755 /opt/builder/build-loop.sh /opt/builder/build-version.sh

# No USER: build-loop.sh starts as root only to create its own directories
# on the volume, then runs everything as uid 1000 (setpriv).
ENTRYPOINT ["/opt/builder/build-loop.sh"]
