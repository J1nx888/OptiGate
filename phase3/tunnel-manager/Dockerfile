# Multi-stage, as phase3/nftables-manager/Dockerfile: a static Go binary,
# then a minimal image with the two tools it shells out to, `nft`
# (knftables) and `ip` (creating the tunnel interface). The CA bundle and
# HTTPS apt sources follow that Dockerfile's comments.
FROM golang:1.25-bookworm@sha256:3b4a11519ad929d1e1d261a12cff056f0c85b735253d7d861346b9c6f8b36437 AS build
# Built with phase3/ as the context, for the shared ../gocommon module
# its go.mod points at.
WORKDIR /src/tunnel-manager
COPY gocommon/ /src/gocommon/
COPY tunnel-manager/go.mod tunnel-manager/go.sum ./
RUN go mod download
COPY tunnel-manager/ ./
RUN CGO_ENABLED=0 go build -o /pp-tunnel-manager ./cmd/pp-tunnel-manager

FROM debian:bookworm-slim@sha256:e67eeead736ff7bbe258ef088bff683635c561b1fcfefad0806c1df4ab49ce0e
COPY --from=python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016 /etc/ssl/certs/ca-certificates.crt /etc/ssl/certs/ca-certificates.crt
RUN sed -i 's|http://deb.debian.org|https://deb.debian.org|g' /etc/apt/sources.list.d/debian.sources \
    && apt-get update && apt-get install -y --no-install-recommends ca-certificates nftables iproute2 \
    && rm -rf /var/lib/apt/lists/*
COPY --from=build /pp-tunnel-manager /usr/local/bin/pp-tunnel-manager

# Root, as nftables-manager: managing nftables and a network interface is
# all this process does.
ENTRYPOINT ["/usr/local/bin/pp-tunnel-manager"]
