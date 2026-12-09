# Garrett Keeler

A one-page portfolio that runs on a Raspberry Pi 2 in a closet. Recruiters get the page. The page is also the project: nginx, a small Python program, Docker, GitHub Actions, and a Cloudflare Tunnel, written so a beginner can read every file and explain it.

The Pi already runs Pi-hole. This site does not use port 80 or port 53, and it does not change DNS. Setup steps for the Pi are in [DEPLOY.md](DEPLOY.md).

![The portfolio running on a PC. The panel says Demo because this computer is not the Pi.](docs/screenshot.png)

The screenshot was taken on a PC, not on the Pi. The amber **Demo** label is intentional. The load and memory numbers are real for that PC. CPU temperature and Pi-hole say unavailable or not configured, because that PC does not have them. Nothing on the panel is invented.

## What is on the page

The words live in [content/site.json](content/site.json). Edit that file and refresh the browser. You do not rebuild the container to change text. Lines that start with `TODO` are placeholders for Garrett to rewrite: the bio, the degree name, and the project descriptions.

Known facts on the page: San Ramon, California; Google IT Support Professional Certificate; studying for AWS Certified Cloud Practitioner (CLF-C02) and LPI Linux Essentials; WGU student since August 2026. There is no phone number, email, street address, employer name, or clearance.

The dark panel is titled "This site runs on a Raspberry Pi in my closet." It shows CPU temperature, uptime, load, CPU use, memory, and Pi-hole totals for today (queries, ads blocked, percent). Pi-hole's password stays on the Pi. The public JSON does not include it, and it does not include which sites were queried.

Off the Pi, the panel's mode is `demo` when it can read the machine it is on, and `unavailable` when it cannot. Missing values are `null`. The page shows an em dash, not a fake zero.

## How the pieces fit

A browser talks only to Cloudflare. Cloudflare talks to `cloudflared`, which is running on the Pi and made an outbound connection. `cloudflared` forwards to nginx inside one container, on port 8088 of the Pi. Nginx serves the HTML, CSS, and JavaScript. When the page asks for `/api/metrics`, nginx asks a Python program on `127.0.0.1` inside the same container. Python reads the Pi's `/proc` and `/sys` (mounted read-only) and, if you configured it, Pi-hole's API on the Pi. It remembers the result for a few seconds so a burst of visitors does not hammer the Pi.

```mermaid
flowchart LR
  browser[Browser]
  cloudflare[Cloudflare]
  tunnel[cloudflared on the Pi]
  nginx[nginx in the container]
  python[Python metrics]
  sensors["Pi /proc and /sys"]
  pihole[Pi-hole]
  browser --> cloudflare --> tunnel --> nginx
  nginx -->|/api/metrics| python
  python --> sensors
  python --> pihole
```

On a test PC the same container used about 15 MB of RAM, with a 128 MB ceiling so a bug cannot starve Pi-hole on a 1 GB Pi 2.

## How a deploy works

GitHub Actions runs the tests on every pull request, and builds the image for `linux/amd64` (a normal PC) and `linux/arm/v7` (the Pi 2). A push to `main` publishes `ghcr.io/garrett-keeler/portfolio`.

The Pi is not opened to the internet, and GitHub is not given a key to the home network. A systemd timer on the Pi runs [deploy/update.sh](deploy/update.sh) every 30 minutes. The script pulls the new image and restarts this container only. If the pull fails, the script stops and the old container keeps running. Before it pulls, it tags the running image as `:previous` so you can roll back. The steps are in [DEPLOY.md](DEPLOY.md).

Watchtower was the other option: a container that polls the registry and restarts containers when the image changes. It was not used. It would sit in memory on a 1 GB Pi that is already running Pi-hole, and if it is not labeled carefully it can restart every container it can see, including Pi-hole. A 30-line script and a timer are idle until they run, and they only touch this project. You can read the script out loud.

## Why cloudflared is not a container

Checked on 2026-12-09:

- `nginx:1.28.0-alpine` publishes `linux/amd64` and `linux/arm/v7`. The portfolio image is based on it. Python is Alpine's `python3` package, installed for whichever architecture the image is built for.
- `cloudflare/cloudflared:2026.12.0` and `:latest` publish `linux/amd64` and `linux/arm64` only. There is no `linux/arm/v7` manifest, so that image will not run on a Pi 2.
- Cloudflare's release file `cloudflared-linux-armhf` (2026.12.0) is a static 32-bit ARM binary built with `GOARM=7`, which matches the Pi 2. `cloudflared-linux-arm` is the older `GOARM=5` build. `cloudflared-linux-arm64` will not run on this board.

DEPLOY.md installs the `armhf` binary and runs it as a systemd service. One process, no extra container, and it does not listen on port 80 or 53.

## Run it on a PC

Docker is required.

```bash
cp .env.example .env
docker compose up --build
```

Open `http://127.0.0.1:8088/`. The panel should say **Demo**. `/healthz` returns `ok`.

Leave `PIHOLE_BASE_URL` empty unless a Pi-hole is reachable from the container. The variables are explained in [.env.example](.env.example).

## Tests

```bash
python3 -m unittest discover -s tests -v
```

They check temperature parsing, the shape of `/api/metrics`, and that a dead or nonsense Pi-hole returns `unavailable` with null counts instead of crashing or inventing zeros. No third-party Python packages.

## Files worth being able to explain

| File | What it is |
| --- | --- |
| `content/site.json` | The words on the page |
| `web/` | HTML, CSS, and one script. No build step |
| `metrics.py` | Reads the Pi and Pi-hole, serves JSON |
| `nginx/nginx.conf` | Serves files, proxies `/api/`, sets headers |
| `Dockerfile` | One image: nginx plus Python |
| `docker-compose.yml` | How the Pi runs that image |
| `.github/workflows/ci.yml` | Tests, then the arm/v7 and amd64 build |
| `deploy/update.sh` | What the Pi runs to pull a new image |

## Security notes, in short

The container's disk is read-only. Every Linux capability is dropped, then three are added back so nginx can switch from root to the `nginx` user (`CHOWN`, `SETUID`, `SETGID`). `/proc` and `/sys` are mounted read-only. The metrics program only opens the sensor files, not the process list. The Pi-hole secret is an environment variable inside the container. `docker inspect` on the Pi can show it, which is fine: someone who can do that already controls the Pi. Do not commit `.env`.
