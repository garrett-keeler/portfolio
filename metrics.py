"""Serve /api/metrics and /healthz for the portfolio site.

The page polls /api/metrics. This program reads the Pi's /proc and /sys
files and, if configured, asks Pi-hole for today's query totals. The
Pi-hole password stays in an environment variable and is never copied
into the JSON response.

When a file or Pi-hole cannot be read, the field is null and the status
says unavailable. This program does not invent numbers.

Environment:
  HOST_PROC, HOST_SYS       directories to read (defaults: /proc and /sys)
  PIHOLE_BASE_URL           empty skips Pi-hole; example http://host.docker.internal
  PIHOLE_API_VERSION        auto, v5, or v6
  PIHOLE_API_SECRET         v5 API token, or v6 app password
  METRICS_CACHE_SECONDS     reuse one reading for this many seconds (2-60)
  METRICS_BIND, METRICS_PORT  where this program listens
"""

from __future__ import annotations

import json
import logging
import os
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

log = logging.getLogger("metrics")

PIHOLE_TIMEOUT = 2.0

# Visitors cannot choose the Pi-hole URL. It comes from the environment only.
_sid = None
_sid_until = 0.0
_cpu_prev = None
_cache_lock = threading.Lock()
_cache = {"at": 0.0, "payload": None}


class FetchError(Exception):
    def __init__(self, kind: str) -> None:
        super().__init__(kind)
        self.kind = kind


def reset_state() -> None:
    """Clear cached readings. Tests use this so one test cannot affect the next."""
    global _sid, _sid_until, _cpu_prev
    _sid = None
    _sid_until = 0.0
    _cpu_prev = None
    with _cache_lock:
        _cache["at"] = 0.0
        _cache["payload"] = None


def env_str(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def env_path(name: str, default: str) -> str:
    return env_str(name) or default


def cache_seconds() -> int:
    raw = env_str("METRICS_CACHE_SECONDS", "5")
    try:
        value = int(raw)
    except ValueError:
        return 5
    if value < 2:
        return 2
    if value > 60:
        return 60
    return value


def iso_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def read_text(path: str) -> str | None:
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            return handle.read()
    except OSError:
        return None


def host_proc(*parts: str) -> str:
    return os.path.join(env_path("HOST_PROC", "/proc"), *parts)


def host_sys(*parts: str) -> str:
    return os.path.join(env_path("HOST_SYS", "/sys"), *parts)


def parse_cpu_temp_c(text: str | None) -> float | None:
    """Convert the Pi sensor file to degrees C.

    The file holds millidegrees, so 45321 means 45.3 C. Values outside
    0..125 C are rejected so a bad read cannot look like a real temperature.
    """
    if text is None:
        return None
    raw = text.replace("\x00", "").strip()
    if not raw:
        return None
    try:
        milli = int(raw)
    except ValueError:
        return None
    if milli < 0 or milli > 125000:
        return None
    return round(milli / 1000.0, 1)


def parse_uptime_seconds(text: str | None) -> int | None:
    if not text:
        return None
    parts = text.replace("\x00", "").split()
    if not parts:
        return None
    try:
        seconds = float(parts[0])
    except ValueError:
        return None
    if seconds < 0:
        return None
    return int(seconds)


def parse_loadavg(text: str | None) -> list[float] | None:
    if not text:
        return None
    parts = text.split()
    if len(parts) < 3:
        return None
    try:
        values = [float(parts[0]), float(parts[1]), float(parts[2])]
    except ValueError:
        return None
    if any(value < 0 for value in values):
        return None
    return [round(value, 2) for value in values]


def parse_meminfo(text: str | None) -> dict | None:
    """Used memory is total minus available, so caches are not counted as used."""
    if not text:
        return None
    values: dict[str, int] = {}
    for line in text.splitlines():
        if ":" not in line:
            continue
        key, rest = line.split(":", 1)
        bits = rest.strip().split()
        if not bits:
            continue
        try:
            values[key] = int(bits[0]) * 1024
        except ValueError:
            continue
    total = values.get("MemTotal")
    available = values.get("MemAvailable")
    if not total or available is None or total <= 0:
        return None
    used = max(total - available, 0)
    return {
        "total_bytes": total,
        "available_bytes": available,
        "used_bytes": used,
        "used_percent": round(used / total * 100.0, 1),
    }


def parse_cpu_count(text: str | None) -> int | None:
    if not text:
        return None
    # Lowercase "processor" lines are the cores. ARM cpuinfo also has a
    # capital "Processor" model line, which this does not count.
    count = sum(1 for line in text.splitlines() if line.startswith("processor"))
    return count or None


def parse_proc_stat(text: str | None) -> tuple[int, int] | None:
    """Return (total_jiffies, idle_jiffies) from the aggregate cpu line.

    Idle includes iowait. Guest time is already counted in user, so it is
    not added again. proc(5) documents that.
    """
    if not text:
        return None
    for line in text.splitlines():
        if not line.startswith("cpu "):
            continue
        numbers = []
        for part in line.split()[1:]:
            try:
                numbers.append(int(part))
            except ValueError:
                return None
        if len(numbers) < 4:
            return None
        core = numbers[:8] if len(numbers) >= 8 else numbers
        idle = numbers[3] + (numbers[4] if len(numbers) > 4 else 0)
        return (sum(core), idle)
    return None


def cpu_percent_from_samples(previous: tuple[int, int] | None, current: tuple[int, int] | None) -> float | None:
    if previous is None or current is None:
        return None
    total_delta = current[0] - previous[0]
    idle_delta = current[1] - previous[1]
    if total_delta <= 0 or idle_delta < 0 or idle_delta > total_delta:
        return None
    used = total_delta - idle_delta
    return round(used / total_delta * 100.0, 1)


def read_cpu_percent() -> float | None:
    global _cpu_prev
    sample = parse_proc_stat(read_text(host_proc("stat")))
    previous = _cpu_prev
    if sample is not None:
        _cpu_prev = sample
    if sample is None:
        return None
    return cpu_percent_from_samples(previous, sample)


def parse_model(text: str | None) -> str | None:
    if not text:
        return None
    model = text.replace("\x00", "").strip()
    return model or None


def read_model() -> str | None:
    return parse_model(read_text(host_sys("firmware", "devicetree", "base", "model"))) or parse_model(
        read_text(host_proc("device-tree", "model"))
    )


def is_raspberry_pi(model: str | None) -> bool:
    return bool(model) and "raspberry pi" in model.lower()


def _num(value: object) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.strip())
        except ValueError:
            return None
    return None


def _count(value: object) -> int | None:
    number = _num(value)
    if number is None or number < 0:
        return None
    return int(round(number))


def _percent(value: object, blocked: int | None, total: int | None) -> float | None:
    number = _num(value)
    if number is None and blocked is not None and total:
        number = blocked / total * 100.0
    if number is None:
        return 0.0 if total == 0 else None
    if number < 0 or number > 100.05:
        return None
    return round(min(number, 100.0), 1)


def parse_pihole_v5(data: object) -> dict | None:
    """Pi-hole v5 summaryRaw. Counts are strings. A wrong token often returns []."""
    if not isinstance(data, dict):
        return None
    if data.get("FTLnotrunning") is True:
        return None
    queries = _count(data.get("dns_queries_today"))
    blocked = _count(data.get("ads_blocked_today"))
    if queries is None or blocked is None:
        return None
    return {
        "queries_today": queries,
        "ads_blocked_today": blocked,
        "ads_blocked_percent": _percent(data.get("ads_percentage_today"), blocked, queries),
    }


def parse_pihole_v6(data: object) -> dict | None:
    """Pi-hole v6 GET /api/stats/summary. The field we want is queries.percent_blocked."""
    if not isinstance(data, dict):
        return None
    queries_block = data.get("queries")
    if not isinstance(queries_block, dict):
        return None
    queries = _count(queries_block.get("total"))
    blocked = _count(queries_block.get("blocked"))
    if queries is None or blocked is None:
        return None
    percent = queries_block.get("percent_blocked")
    if percent is None:
        percent = queries_block.get("percent")
    return {
        "queries_today": queries,
        "ads_blocked_today": blocked,
        "ads_blocked_percent": _percent(percent, blocked, queries),
    }


def pihole_result(reason: str) -> dict:
    messages = {
        "not_configured": "Pi-hole is not configured.",
        "down": "Pi-hole is unavailable.",
        "auth": "Pi-hole is unavailable. The API secret was rejected.",
        "bad_response": "Pi-hole is unavailable. The response was not usable.",
        "bad_config": "Pi-hole is unavailable. Check PIHOLE_BASE_URL.",
        "not_found": "Pi-hole is unavailable.",
    }
    status = "not_configured" if reason == "not_configured" else "unavailable"
    return {
        "status": status,
        "queries_today": None,
        "ads_blocked_today": None,
        "ads_blocked_percent": None,
        "message": messages.get(reason, "Pi-hole is unavailable."),
    }


def valid_base(url: str) -> bool:
    parts = urllib.parse.urlparse(url.strip())
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return False
    # A password in the URL would be too easy to leak into a log. Refuse it.
    if parts.username or parts.password or "@" in parts.netloc:
        return False
    return True


def normalize_base(url: str) -> str:
    url = url.strip().rstrip("/")
    for suffix in ("/admin/api.php", "/admin"):
        if url.endswith(suffix):
            url = url[: -len(suffix)]
            break
    return url.rstrip("/")


def http_request(url: str, method: str = "GET", body: dict | None = None, headers: dict | None = None) -> tuple[int, object]:
    """Return (status, parsed JSON). The error text never includes the URL or the secret."""
    request_headers = {"Accept": "application/json", "User-Agent": "portfolio-metrics"}
    if headers:
        request_headers.update(headers)
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        request_headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=request_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=PIHOLE_TIMEOUT) as response:
            raw = response.read(1_000_001)
            status = response.status
    except urllib.error.HTTPError as exc:
        raw = exc.read(1_000_001) if exc.fp else b""
        status = exc.code
    except (urllib.error.URLError, TimeoutError, OSError):
        raise FetchError("down") from None
    if len(raw) > 1_000_000:
        raise FetchError("bad_response")
    if not raw:
        return status, None
    try:
        parsed = json.loads(raw.decode("utf-8", errors="replace"))
    except json.JSONDecodeError:
        if status == 404:
            raise FetchError("not_found")
        raise FetchError("bad_response")
    return status, parsed


def clear_sid() -> None:
    global _sid, _sid_until
    _sid = None
    _sid_until = 0.0


def current_sid() -> str | None:
    if _sid and time.monotonic() < _sid_until:
        return _sid
    return None


def login_v6(base: str, secret: str) -> str:
    """Trade the app password for a session id. The id stays in memory."""
    global _sid, _sid_until
    existing = current_sid()
    if existing:
        return existing
    status, data = http_request(base + "/api/auth", method="POST", body={"password": secret})
    if status != 200 or not isinstance(data, dict):
        clear_sid()
        raise FetchError("auth")
    session = data.get("session") if isinstance(data.get("session"), dict) else {}
    sid = session.get("sid")
    if not sid or session.get("valid") is False:
        clear_sid()
        raise FetchError("auth")
    try:
        seconds = float(session.get("validity"))
    except (TypeError, ValueError):
        seconds = 300.0
    if seconds <= 0:
        seconds = 300.0
    _sid = str(sid)
    # Refresh before Pi-hole drops the session, so we are not logging in every time.
    _sid_until = time.monotonic() + (seconds * 0.8)
    return _sid


def query_v6(base: str, secret: str) -> dict:
    url = base + "/api/stats/summary"
    sid = current_sid() if secret else None
    headers = {"X-FTL-SID": sid} if sid else {}
    status, data = http_request(url, headers=headers)
    if status == 404:
        raise FetchError("not_found")
    if status == 401:
        if not secret:
            raise FetchError("auth")
        clear_sid()
        sid = login_v6(base, secret)
        status, data = http_request(url, headers={"X-FTL-SID": sid})
        if status == 401:
            clear_sid()
            raise FetchError("auth")
        if status == 404:
            raise FetchError("not_found")
    if status != 200:
        raise FetchError("bad_response")
    parsed = parse_pihole_v6(data)
    if parsed is None:
        raise FetchError("bad_response")
    return parsed


def query_v5(base: str, secret: str) -> dict:
    # summaryRaw returns plain numbers. The other summary endpoint adds commas,
    # which we would have to refuse rather than guess.
    url = base + "/admin/api.php?summaryRaw"
    if secret:
        url += "&auth=" + urllib.parse.quote(secret, safe="")
    status, data = http_request(url)
    if status == 401:
        raise FetchError("auth")
    if status != 200:
        raise FetchError("bad_response")
    if isinstance(data, dict) and data.get("FTLnotrunning") is True:
        raise FetchError("down")
    parsed = parse_pihole_v5(data)
    if parsed is None:
        # A rejected v5 token often comes back as [] with HTTP 200.
        raise FetchError("auth" if secret else "bad_response")
    return parsed


def query_pihole(base: str, version: str, secret: str) -> dict:
    if not base:
        return pihole_result("not_configured")
    if not valid_base(base):
        return pihole_result("bad_config")
    base = normalize_base(base)
    version = (version or "auto").lower()
    if version not in ("auto", "v5", "v6"):
        return pihole_result("bad_config")
    try:
        if version == "v5":
            parsed = query_v5(base, secret)
        elif version == "v6":
            parsed = query_v6(base, secret)
        else:
            try:
                parsed = query_v6(base, secret)
            except FetchError as exc:
                # Auth failed on v6: do not send that secret to the v5 URL.
                if exc.kind not in ("not_found", "bad_response"):
                    raise
                parsed = query_v5(base, secret)
    except FetchError as exc:
        log.info("pi-hole unavailable: %s", exc.kind)
        return pihole_result(exc.kind)
    return {
        "status": "ok",
        "queries_today": parsed["queries_today"],
        "ads_blocked_today": parsed["ads_blocked_today"],
        "ads_blocked_percent": parsed["ads_blocked_percent"],
        "message": None,
    }


def fallback_payload() -> dict:
    return {
        "mode": "unavailable",
        "message": "Unavailable: metrics could not be collected.",
        "is_raspberry_pi": False,
        "host_model": None,
        "collected_at": iso_now(),
        "cache_seconds": cache_seconds(),
        "cpu_temp_c": None,
        "uptime_seconds": None,
        "load_avg": None,
        "cpu_count": None,
        "cpu_percent": None,
        "memory": None,
        "pihole": pihole_result("down"),
    }


def collect_metrics() -> dict:
    model = read_model()
    pi = is_raspberry_pi(model)
    temp = parse_cpu_temp_c(read_text(host_sys("class", "thermal", "thermal_zone0", "temp")))
    uptime = parse_uptime_seconds(read_text(host_proc("uptime")))
    load = parse_loadavg(read_text(host_proc("loadavg")))
    memory = parse_meminfo(read_text(host_proc("meminfo")))
    cpu_count = parse_cpu_count(read_text(host_proc("cpuinfo")))
    cpu_percent = read_cpu_percent()
    have_host = any(value is not None for value in (uptime, load, memory))
    if not have_host:
        mode = "unavailable"
        message = "Unavailable: system files could not be read."
    elif pi:
        mode = "live"
        message = "Live readings from this Raspberry Pi."
        if temp is None:
            message = "Live readings from this Raspberry Pi. CPU temperature is unavailable."
    else:
        mode = "demo"
        message = (
            "Demo: this computer is not the Raspberry Pi. "
            "These are real readings from this machine. "
            "Missing values are unavailable, not guesses."
        )
    pihole = query_pihole(env_str("PIHOLE_BASE_URL"), env_str("PIHOLE_API_VERSION", "auto"), env_str("PIHOLE_API_SECRET"))
    payload = {
        "mode": mode,
        "message": message,
        "is_raspberry_pi": pi,
        "host_model": model,
        "collected_at": iso_now(),
        "cache_seconds": cache_seconds(),
        "cpu_temp_c": temp,
        "uptime_seconds": uptime,
        "load_avg": load,
        "cpu_count": cpu_count,
        "cpu_percent": cpu_percent,
        "memory": memory,
        "pihole": pihole,
    }
    log.info("collected mode=%s pihole=%s", payload["mode"], payload["pihole"]["status"])
    return payload


def _cached_collect() -> dict:
    # One refresh at a time. A burst of visitors waits, then shares the result,
    # so they cannot stampede Pi-hole. Failures are cached too, for a few seconds.
    now = time.monotonic()
    with _cache_lock:
        cached = _cache["payload"]
        if cached is not None and now - _cache["at"] < cache_seconds():
            return cached
        payload = collect_metrics()
        _cache["at"] = time.monotonic()
        _cache["payload"] = payload
        return payload


def get_payload() -> dict:
    try:
        return _cached_collect()
    except Exception:
        log.exception("metrics collection failed")
        return fallback_payload()


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        path = urllib.parse.urlparse(self.path).path
        if len(path) > 1 and path.endswith("/"):
            path = path[:-1]
        if path == "/healthz":
            self._send(200, b"ok\n", "text/plain; charset=utf-8")
            return
        if path == "/api/metrics":
            body = (json.dumps(get_payload(), indent=2) + "\n").encode("utf-8")
            self._send(200, body, "application/json; charset=utf-8")
            return
        self._send(404, b'{"error":"not found"}\n', "application/json; charset=utf-8")

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt: str, *args: object) -> None:
        # Nginx already logs the request. Skipping this avoids query strings.
        return


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", stream=sys.stdout)
    bind = env_str("METRICS_BIND", "127.0.0.1") or "127.0.0.1"
    try:
        port = int(env_str("METRICS_PORT", "8081") or "8081")
    except ValueError:
        port = 8081
    server = ThreadingHTTPServer((bind, port), Handler)
    log.info("listening on %s:%s", bind, port)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.server_close()


if __name__ == "__main__":
    main()
