# gocommon

Code the Go services under `phase3/` share: each used to keep
its own copy. Every service's `go.mod` points at this folder with a
`replace` directive, so it is built from the checkout, never downloaded,
and each service's image is built with `phase3/` as its context.

```
systemd/     READY=1 and the watchdog pings
dockeruser/  the one rule a service keeps in Docker's DOCKER-USER chain
sqlitedb/    opening the shared database with common/db.py's lock wait
boxaddr/     the box's own address, read from DASHBOARD_URL
ports/       the DNS, Squid and sni-router ports the redirects use
netrange/    the destinations that are never the public internet
```

Run its tests from this folder with `go vet ./... && go test ./...`, as
for the services.
