# Multi-stage: compile the static Go binary (no CGO, no external
# runtime dependencies -- internal/arpio and internal/ipc are pure Go,
# no CLI shellouts the way nftables-manager needs `nft`), then run it in
# a minimal image. Everything privileged this process needs
# (CAP_NET_RAW, host networking to see the real LAN interface) is
# granted at the container level, not baked into the image.
FROM golang:1.25-bookworm@sha256:3b4a11519ad929d1e1d261a12cff056f0c85b735253d7d861346b9c6f8b36437 AS build
# Built with phase3/ as the context, for the shared ../gocommon module
# its go.mod points at.
WORKDIR /src/arp-worker
COPY gocommon/ /src/gocommon/
COPY arp-worker/go.mod arp-worker/go.sum ./
RUN go mod download
COPY arp-worker/ ./
RUN CGO_ENABLED=0 go build -o /pp-arp-worker ./cmd/pp-arp-worker

FROM debian:bookworm-slim@sha256:e67eeead736ff7bbe258ef088bff683635c561b1fcfefad0806c1df4ab49ce0e
COPY --from=build /pp-arp-worker /usr/local/bin/pp-arp-worker
ENTRYPOINT ["/usr/local/bin/pp-arp-worker"]
