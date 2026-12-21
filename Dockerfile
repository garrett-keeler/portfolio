# Portfolio image for a Raspberry Pi 2 (linux/arm/v7) and a normal PC (linux/amd64).
#
# nginx:1.28.0-alpine publishes both of those architectures (checked 2026-12-09).
# Python comes from Alpine's packages, which match the image architecture.
# The official cloudflared image does not publish linux/arm/v7, so it is not used.
# DEPLOY.md installs cloudflared on the Pi as a normal program instead.

FROM nginx:1.28.0-alpine

LABEL org.opencontainers.image.source="https://github.com/garrett-keeler/portfolio" \
      org.opencontainers.image.title="portfolio" \
      org.opencontainers.image.description="Garrett Keeler portfolio site"

RUN apk add --no-cache python3

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    METRICS_BIND=127.0.0.1 \
    METRICS_PORT=8081

COPY nginx/nginx.conf /etc/nginx/nginx.conf
COPY nginx/headers.conf /etc/nginx/headers.conf
COPY docker/entrypoint.sh /entrypoint.sh
COPY metrics.py /app/metrics.py
COPY web/ /usr/share/nginx/html/
COPY content/site.json /usr/share/nginx/html/content/site.json

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 \
  CMD python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/healthz', timeout=2).read()"

ENTRYPOINT ["/bin/sh", "/entrypoint.sh"]
