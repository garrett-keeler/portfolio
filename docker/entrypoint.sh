#!/bin/sh
# Start the metrics program and nginx.
# If either one exits, stop the other and exit so Docker restarts the container.
# Logs from both programs go to this container's stdout and stderr.

set -eu

mkdir -p /tmp/nginx/client_body /tmp/nginx/proxy /tmp/nginx/fastcgi /tmp/nginx/uwsgi /tmp/nginx/scgi

# Fail here, with a clear message, if the nginx config is wrong.
nginx -t

echo "portfolio: starting metrics and nginx"

python3 -u /app/metrics.py &
metrics_pid=$!

# Nginx returns 502 if it starts before this port is open.
tries=0
while [ "$tries" -lt 50 ]; do
  if python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8081/healthz', timeout=1).read()" >/dev/null 2>&1; then
    break
  fi
  tries=$((tries + 1))
  sleep 0.1
done

nginx -g "daemon off;" &
nginx_pid=$!

stop_children() {
  kill "$metrics_pid" "$nginx_pid" 2>/dev/null || true
}

trap 'stop_children; exit 0' TERM INT

# BusyBox sh cannot wait on "whichever child exits first", so poll.
while kill -0 "$metrics_pid" 2>/dev/null && kill -0 "$nginx_pid" 2>/dev/null; do
  sleep 2
done

stop_children
wait || true
exit 1
