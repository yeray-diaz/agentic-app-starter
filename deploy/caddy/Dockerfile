# Caddy with the mholt/caddy-ratelimit plugin (official caddy:2-alpine does not include it).
# Pinned Caddy version + plugin commit so the binary is reproducible.
FROM caddy:2.11.9-builder AS builder
RUN xcaddy build v2.11.9 \
    --with github.com/mholt/caddy-ratelimit@5625512f24f6f59d6f64fb3aafe5eecff0b286db

FROM caddy:2.11.9-alpine
COPY --from=builder /usr/bin/caddy /usr/bin/caddy
