# HTTPS front for the dashboard -- see haproxy.cfg for the design.
# debian:bookworm-slim + apt haproxy, same base and package as
# sni-router/Dockerfile (including its CA-bundle bootstrap: bookworm-slim
# ships no CA bundle, so apt over HTTPS can't verify deb.debian.org until
# one is copied in).
FROM debian:bookworm-slim@sha256:e67eeead736ff7bbe258ef088bff683635c561b1fcfefad0806c1df4ab49ce0e

COPY --from=python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016 /etc/ssl/certs/ca-certificates.crt /etc/ssl/certs/ca-certificates.crt
RUN sed -i 's|http://deb.debian.org|https://deb.debian.org|g' /etc/apt/sources.list.d/debian.sources \
    && apt-get update && apt-get install -y --no-install-recommends haproxy libcap2-bin \
    && rm -rf /var/lib/apt/lists/*

# kids-tls (kids.cfg, internal #174) binds port 443 as the non-root `proxy`
# user, which needs a file capability on the binary. On a copy, so the
# dashboard-tls service keeps running the untouched one under
# no-new-privileges.
RUN cp /usr/sbin/haproxy /usr/local/sbin/haproxy-lowport \
    && setcap 'cap_net_bind_service=+ep' /usr/local/sbin/haproxy-lowport

COPY dashboard-tls/haproxy.cfg /etc/haproxy/haproxy.cfg
COPY dashboard-tls/kids.cfg /etc/haproxy/kids.cfg
COPY dashboard-tls/entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh \
    && mkdir -p /tls && chown proxy:proxy /tls

# The `proxy` user (uid 13), the same uid the dashboard runs as, so it can
# read the certificate the dashboard writes (mode 600). Needs no
# privileges: 8787 isn't a privileged port.
USER proxy
EXPOSE 8787 443
ENTRYPOINT ["/entrypoint.sh"]
