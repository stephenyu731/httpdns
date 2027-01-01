FROM debian:bookworm-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        unbound \
        ca-certificates \
    && rm -rf /var/lib/apt/lists/*

EXPOSE 53/tcp 53/udp

CMD ["unbound", "-d", "-c", "/etc/unbound/unbound.conf"]
