FROM debian:bookworm-slim@sha256:e67eeead736ff7bbe258ef088bff683635c561b1fcfefad0806c1df4ab49ce0e

# The sed below forces the base image's apt sources to HTTPS -- see
# controller/Dockerfile's own comment on this same fix for the full story
# (a live-confirmed plain-HTTP apt fetch corruption against deb.debian.org,
# HTTPS unaffected). debian:bookworm-slim ships with NO ca-certificates
# package at all, so switching straight to HTTPS is a chicken-and-egg
# problem -- apt can't TLS-verify the mirror to fetch the very package
# that would let it verify anything (confirmed live 2026-09-20 on the
# smoke-test VM: build failed with "No system certificates available"/
# "Package 'ca-certificates' has no installation candidate", exactly
# proxy/Dockerfile's own documented reason for this same bootstrap step,
# which this file had omitted). Fixed the same way: bootstrap the CA
# bundle from python:3.12-slim (already used elsewhere in this repo's
# images) as a plain file copy of a standard root bundle, not a
# relaxation of TLS verification -- the real ca-certificates package
# below then installs/reconciles it properly via apt for everything after.
COPY --from=python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016 /etc/ssl/certs/ca-certificates.crt /etc/ssl/certs/ca-certificates.crt
#
# haproxy: Debian bookworm's own package (2.6.12 as of this writing), NOT
# a `haproxy:*` Docker Hub image. Confirmed live 2026-09-19 on the
# smoke-test VM: this directory's own haproxy.cfg.template needs
# `source ... usesrc clientip` (client-IP spoofing via Linux TPROXY,
# still used regardless of which mode Squid's own https_port listens
# in -- see that file's squid_backend comment), which needs HAProxy
# compiled with Linux TPROXY support -- `haproxy -vv` on this
# exact package shows `+LINUX_TPROXY +TPROXY` and "Built with transparent
# proxy support using: IP_TRANSPARENT IPV6_TRANSPARENT IP_FREEBIND". The
# official Docker Hub `haproxy:*` images were only ever tested with an
# unrelated config syntax mistake still in place, so whether they also
# lack this specifically was never actually isolated -- this package is
# the one path confirmed working end to end, and it mirrors this
# project's own existing precedent (proxy/Dockerfile hit the same class
# of "the generic package/image might not have what we need" lesson with
# Squid's own squid-openssl vs. plain squid). Pin the version explicitly
# once a real upgrade is ever needed (see docs/server/deployment.md)
# rather than floating with whatever bookworm's repo currently has.
#
# iproute2/nftables: entrypoint.sh's own squid-relay redirect (native
# `nft`, in its own table) and the `ip route replace` that makes Squid's
# reply route back correctly (see that script's own comments) need both.
# `iptables` was dropped 2026-09-21+ (the internal development log, Bug 3b) along with the
# old fwmark/policy-route design it supported -- confirmed live that a
# `nat`-hook chain never sees a locally-generated packet's own mark on
# this platform, in either `iptables` (nft-compat) or native `nft`
# syntax, so there was no remaining reason to keep both tools installed.
RUN sed -i 's|http://deb.debian.org|https://deb.debian.org|g' /etc/apt/sources.list.d/debian.sources \
    && apt-get update && apt-get install -y --no-install-recommends \
        haproxy \
        iproute2 \
        nftables \
        ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# No privilege drop (no `user`/`group` directive in haproxy.cfg.template)
# -- haproxy runs as the container's own root, capability-scoped by
# docker-compose.yml's `cap_add: NET_ADMIN` rather than full unrestricted
# root. Same pattern this project's other infrastructure services already
# use (phase3/nftables-manager, phase3/arp-worker, controller) -- none of
# them drop privileges internally either. If a future change adds
# `user`/`group` here for defense-in-depth, revisit this: Squid's own
# Dockerfile needed `setcap cap_net_admin=+ep` on its binary specifically
# because its Debian package setuid()s to an unprivileged user internally
# regardless of container-level capabilities, silently dropping the
# capability in the process (see proxy/Dockerfile's own comment) --
# haproxy's package has no such compiled-in default, so this doesn't
# apply today, but would need the identical fix if that ever changes.

RUN mkdir -p /config/sni_router

COPY sni-router/haproxy.cfg.template /etc/haproxy/haproxy.cfg.template
COPY sni-router/entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

# nftables redirects a bump_v4 device's own tcp/443 traffic here --
# replacing what used to be a direct redirect to Squid's own https_port
# (see proxy/squid.conf.template's PORT/TLS section for the full
# history). The stats page (see entrypoint.sh) is loopback-bound by
# default and deliberately not listed here, same treatment
# proxy/Dockerfile gives its own loopback-only 3128.
EXPOSE 3130

ENTRYPOINT ["/entrypoint.sh"]
