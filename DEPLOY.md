# Put the site on the Raspberry Pi

This is the click-by-click version. You type every command on the Pi yourself, over SSH. Each command is preceded by one sentence that says what it does.

The Pi in this guide is a Raspberry Pi 2 running 32-bit Raspberry Pi OS, already running Pi-hole, on your home network. The site is published with a Cloudflare Tunnel. You do not forward a port on your router.

## What this will not touch

- Pi-hole's DNS (port 53) and Pi-hole's web page (usually port 80).
- Pi-hole's upstream servers, blocklists, or the `pihole-FTL` service.
- Your router's port forwarding. Leave it alone. The tunnel makes an outbound connection.

The site listens on port **8088**. If something on your Pi already uses 8088, change `HOST_PORT` in `.env`. Do not move Pi-hole to make room.

`docker compose` commands in this guide are run from the `portfolio` folder. Compose only touches the project in the current folder. It will not restart a Pi-hole container that lives somewhere else.

## 1. Check the Pi before you install anything

This prints the CPU type. On a Pi 2 with 32-bit Raspberry Pi OS it should say `armv7l`.

```bash
uname -m
```

If it says `aarch64`, stop. That is 64-bit Raspberry Pi OS. This project is built for the Pi 2's 32-bit system (`linux/arm/v7`). The 64-bit cloudflared binary and a 64-bit-only image will not match these steps.

This asks the Pi's current DNS for an address. Remember whether it works. You will run it again after Docker is installed.

```bash
getent hosts github.com
```

This shows Pi-hole's own status, if Pi-hole was installed with the official installer.

```bash
pihole status
```

If that command is not found, Pi-hole is probably a container. This lists containers. Note the Pi-hole one so you can see later that it is still running.

```bash
docker ps
```

This lists what is listening on the site port, on Pi-hole's web port, and on DNS. You want 80 and 53 taken by Pi-hole, and 8088 free.

```bash
sudo ss -lntup | grep -E ':8088|:80 |:53 '
```

## 2. Install git and curl

This refreshes the package list. It does not upgrade the Pi, and it does not upgrade Pi-hole.

```bash
sudo apt-get update
```

This installs git (to download the site) and curl (to download Docker's installer and cloudflared).

```bash
sudo apt-get install -y git ca-certificates curl
```

## 3. Install Docker

Skip this whole section if `docker version` already prints a version. That is likely if Pi-hole itself is running in Docker. Do not install a second copy.

This downloads Docker's official installer into a file so you can look at it before it runs. It does not install anything yet.

```bash
curl -fsSL https://get.docker.com -o /tmp/get-docker.sh
```

Optional: this opens the installer so you can read it. Press `q` to leave `less`.

```bash
less /tmp/get-docker.sh
```

This runs the installer. It adds Docker's package repository and installs Docker Engine and the Compose plugin for 32-bit ARM. It does not change Pi-hole's DNS settings. Docker does add its own firewall rules, which is why you re-check DNS in a moment.

```bash
sudo sh /tmp/get-docker.sh
```

This lets your user run `docker` without `sudo`. It does not take effect until you log out and back in.

```bash
sudo usermod -aG docker "$USER"
```

This starts Docker now and after every reboot.

```bash
sudo systemctl enable --now docker
```

This closes the SSH session so the group change applies. Connect again with `ssh`, then continue.

```bash
exit
```

This prints the Docker version. You want both a server line and a Compose line.

```bash
docker version
```

This is the same DNS check as before. You want an address again. If it worked before Docker and fails now, stop. Do not change Pi-hole's upstream servers to "fix" it. Get DNS working first.

```bash
getent hosts github.com
```

This checks Pi-hole again. The result should still say Pi-hole is working. If Pi-hole is a container, `docker ps` should still show it.

```bash
pihole status
```

## 4. Get the site and configure it

This moves you to your home folder.

```bash
cd "$HOME"
```

This downloads the site into a `portfolio` folder.

```bash
git clone https://github.com/garrett-keeler/portfolio.git
```

This moves into that folder. Later Compose commands have to be run here.

```bash
cd portfolio
```

This creates your local settings file from the example. `.env` is not committed to git.

```bash
cp .env.example .env
```

This opens the settings file. The values you are likely to change:

- `HOST_PORT=8088` — leave this unless 8088 is already taken. Do not set it to 80 or 53.
- `PIHOLE_BASE_URL` — set this to `http://host.docker.internal` so the container can ask Pi-hole on this same Pi. `host.docker.internal` means "the Pi itself." If Pi-hole's web page is not on port 80, add the port, for example `http://host.docker.internal:8080`. Leave it empty to show "not configured" instead of Pi-hole numbers.
- `PIHOLE_API_VERSION=auto` — leave this. It tries Pi-hole v6, then Pi-hole v5.
- `PIHOLE_API_SECRET` — for v5, the API token from the Pi-hole web page (Settings, API). For v6, an app password from Settings, Web interface / API. Not the session id. Leave it blank if Pi-hole has no password. The browser never sees this value.

In nano, Ctrl+O then Enter saves, and Ctrl+X leaves.

```bash
nano .env
```

## 5. Start the site

This builds the image on the Pi and starts the site in the background. The first build on a Pi 2 takes a few minutes. Port 8088 on the Pi is connected to port 8080 inside the container. Port 80 is not published.

```bash
docker compose up -d --build
```

Do not run the next two commands today. They are for later, after section 8, when GitHub has published the image and you have made the package public. Pulling is easier than building, because the Pi does not have to install packages itself.

```bash
docker compose pull
docker compose up -d
```

This asks the site if it is up. You want the word `ok`.

```bash
curl -fsS http://127.0.0.1:8088/healthz
```

This prints a blank line so the next output does not sit on the same line, then prints the live JSON. On the Pi, `"mode"` should be `"live"`. `"cpu_temp_c"` should be a number like `48.2`. The first time you ask, `"cpu_percent"` is `null` because CPU use needs two readings. Ask again after about 10 seconds and it should be a number. Pi-hole fields are `null` until `PIHOLE_BASE_URL` works; they are never a fake zero.

```bash
echo
curl -fsS http://127.0.0.1:8088/api/metrics
echo
```

This prints the Pi's address on your home network.

```bash
hostname -I
```

On a phone connected to the same Wi-Fi, open `http://THAT_ADDRESS:8088/`. That address is only for your house. Do not put it on a resume, and do not forward it on the router.

This shows memory, so you can see the site is small next to Pi-hole.

```bash
free -h
```

This shows the container's memory. Expect on the order of 20 MB, under the 128 MB cap.

```bash
docker stats --no-stream
```

This prints the latest log lines from nginx and the Python program.

```bash
docker compose logs --tail 50
```

`docker ps` may show `80/tcp` next to this container. That is a label inherited from the nginx base image. It is not published on the Pi. `docker port portfolio-web-1` should show only `8088`.

## 6. Install cloudflared on the Pi

The official `cloudflare/cloudflared` container does not publish a `linux/arm/v7` image (checked 2026-12-09: only `linux/amd64` and `linux/arm64`). A Pi 2 cannot run it. Cloudflare does publish a static 32-bit ARM binary. The `armhf` file is built for ARMv7 (`GOARM=7`), which is this board. Do not download `cloudflared-linux-arm64`.

This downloads that binary into `/tmp`. It does not listen on any port yet, and it does not change DNS.

```bash
curl -fL --output /tmp/cloudflared https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-armhf
```

This makes the file executable and puts it on the system path.

```bash
sudo install -m 755 /tmp/cloudflared /usr/local/bin/cloudflared
```

This prints the version. You want a version number. If you see `Exec format error`, the file does not match the CPU. Re-check `uname -m`.

```bash
cloudflared --version
```

### A temporary public URL, no account

This opens a temporary public address to the site. Leave the window open. Look for a line with a `trycloudflare.com` URL. It does not change Pi-hole, and it does not open a router port. The URL changes every time you start this command, so do not put it on a resume.

```bash
cloudflared tunnel --no-autoupdate --url http://127.0.0.1:8088
```

Press Ctrl+C when you are done. That closes the temporary address.

To keep a temporary tunnel running after you disconnect SSH, install the unit file that is in this repo. Skip this if you are about to make a stable tunnel in the next section. Do not run both at once.

This copies the unit into systemd.

```bash
sudo cp deploy/cloudflared-quick.service /etc/systemd/system/cloudflared-quick.service
```

This tells systemd to read it.

```bash
sudo systemctl daemon-reload
```

This starts the temporary tunnel now and after reboot. The public URL is in the log, and it changes when the service restarts.

```bash
sudo systemctl enable --now cloudflared-quick
```

This prints the log, including the `trycloudflare.com` URL.

```bash
sudo journalctl -u cloudflared-quick -n 40 --no-pager
```

### A stable URL for a resume

A stable name needs a domain on a free Cloudflare account. Buying a domain is outside this guide. Adding a domain to Cloudflare means changing that domain's nameservers at the registrar. That changes DNS for that domain only. It does not change Pi-hole, and it does not change the DNS your home network uses. If the domain has email, copy the existing mail records into Cloudflare before you switch nameservers, or mail will break.

1. Create a free account at <https://dash.cloudflare.com> and add your domain if it is not there yet.
2. Open the Zero Trust area (the free plan covers this). Go to Networks, then Tunnels, then Create a tunnel. Choose Cloudflared. Name it `portfolio`.
3. The page shows an install command and a token. You already installed the ARM binary, so ignore any download step that fetches `cloudflared-linux-amd64` or a `.deb` for another architecture. On the Pi, run only the `service install` command with the token. The token is a secret. Do not commit it, and do not paste it into GitHub.

This saves the tunnel login and installs a systemd service named `cloudflared`. Replace `TOKEN` with the token from the dashboard. This does not change Pi-hole.

```bash
sudo cloudflared service install TOKEN
```

4. In the same dashboard page, add a public hostname. Pick a subdomain, for example `www` or `portfolio`. Service type: **HTTP**. URL: `localhost:8088`. Do not use port 80. Do not choose HTTPS for the service. The site speaks plain HTTP on the Pi. Visitors still get HTTPS from Cloudflare.
5. Save. That creates a DNS record at Cloudflare for the hostname you chose. It does not change Pi-hole.

If the quick tunnel from the previous section is running, this stops it so the two tunnels do not both try to serve the site.

```bash
sudo systemctl disable --now cloudflared-quick
```

This shows whether the named tunnel is running. You want `active (running)`.

```bash
sudo systemctl status cloudflared
```

Open `https://portfolio.example.com` (your real hostname) in a browser. You should see the same page, with the panel in **Live** mode.

## 7. Turn on automatic updates

Do this after section 8, the first time GitHub has published the image and you have made the package public. Until then the timer will fail every pull, and the site you built locally will keep running, which is fine.

The timer runs as root so it can talk to Docker. The script only pulls this project.

This installs the update service and rewrites `/home/pi` to your real home folder, in case your username is not `pi`.

```bash
sed "s#/home/pi#$HOME#g" deploy/portfolio-update.service | sudo tee /etc/systemd/system/portfolio-update.service >/dev/null
```

This installs the timer. It runs about 2 minutes after boot, then every 30 minutes.

```bash
sed "s#/home/pi#$HOME#g" deploy/portfolio-update.timer | sudo tee /etc/systemd/system/portfolio-update.timer >/dev/null
```

This tells systemd to read the new files.

```bash
sudo systemctl daemon-reload
```

This turns the timer on now and after reboot.

```bash
sudo systemctl enable --now portfolio-update.timer
```

This shows the timer. You want `active (waiting)`.

```bash
systemctl status portfolio-update.timer
```

This shows the next time the Pi will check for a new image.

```bash
systemctl list-timers portfolio-update.timer
```

This prints the log from the last update attempt.

```bash
sudo journalctl -u portfolio-update.service -n 40 --no-pager
```

This prints the tunnel log. It does not restart Pi-hole.

```bash
sudo journalctl -u cloudflared -n 40 --no-pager
```

## 8. Let the Pi pull the image from GitHub

GitHub Actions publishes `ghcr.io/garrett-keeler/portfolio` when changes land on `main`. The package is private until you change it, and a private package makes `docker pull` fail with "unauthorized". This guide does not put a GitHub token on the Pi.

After the first green publish on `main`:

1. Open the repository on GitHub.
2. Open Packages, then the package named `portfolio`. (It can also appear under your user: <https://github.com/users/garrett-keeler?tab=packages>.)
3. Package settings, then Change visibility, then Public.

The image is two architectures: `linux/amd64` and `linux/arm/v7`. The Pi pulls the arm/v7 one automatically. CI turns off extra attestation metadata so older Docker on the Pi can still pull. If `docker pull` ever complains about an unknown media type, update Docker with the installer in section 3.

## 9. Change the words

This opens the text of the site. Rewrite the lines that start with `TODO`. Do not add a phone number, email, street address, employer, or clearance.

```bash
nano content/site.json
```

This checks that the file is still valid JSON. If it prints an error, fix the comma or quote it names. Then refresh the browser. No rebuild.

```bash
python3 -m json.tool content/site.json >/dev/null && echo "JSON looks fine"
```

Code changes (HTML, CSS, Python) come from the image. Those show up after the timer pulls a new image, or after you `git pull` and `docker compose up -d --build` on the Pi.

## 10. Roll back

This pauses automatic updates so the next timer run does not undo the rollback.

```bash
sudo systemctl stop portfolio-update.timer
```

This moves you into the site folder.

```bash
cd "$HOME/portfolio"
```

This starts the site from the image that was running before the last successful update. `--pull never` stops Compose from downloading `latest` again. The update script tags that older image as `:previous` before it pulls.

```bash
IMAGE_TAG=previous docker compose up -d --pull never
```

When you want updates again, this starts the timer. The next run will pull `latest`.

```bash
sudo systemctl start portfolio-update.timer
```

## 11. Logs, stop, and remove

This follows the log until you press Ctrl+C. The container keeps running.

```bash
docker compose logs -f
```

This stops the site. It does not stop Pi-hole. Start it again with `docker compose start`.

```bash
docker compose stop
```

This removes the site container. The image stays on the Pi. Pi-hole is not in this folder, so it keeps running.

```bash
docker compose down
```

## If something looks wrong

| What you see | What it usually means |
| --- | --- |
| Panel says **Demo** on the Pi | `/proc` or `/sys` is not the Pi's. Check the two volume lines in `docker-compose.yml`, then `docker compose up -d` again. |
| `"mode": "live"` but temperature is `null` | The sensor file is missing. The message in the JSON says so. The other numbers can still be real. |
| Pi-hole says unavailable | The URL is wrong, Pi-hole is down, or the secret was rejected. Try the Pi's LAN address instead of `host.docker.internal`. For a known v5 install, set `PIHOLE_API_VERSION=v5`. `auto` will not send a v6 rejection on to the v5 URL. |
| Pi-hole says not configured | `PIHOLE_BASE_URL` is empty. That is allowed. |
| `docker pull` says unauthorized | The GitHub package is still private. Section 8. |
| Port 80 conflict | Do not point this site at port 80. Change nothing in Pi-hole. Keep `HOST_PORT=8088`. |
| `Exec format error` from cloudflared | You downloaded the arm64 build, or the OS is 64-bit. Use `cloudflared-linux-armhf` on 32-bit Pi 2. |
