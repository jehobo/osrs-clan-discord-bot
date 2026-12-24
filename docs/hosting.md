# Hosting with Docker

Any Linux machine that stays on will do: a VPS, a home server or a Raspberry Pi (64-bit). The bot needs internet access
but no open ports. Finish [the setup](setup.md) first, and stop the bot on your PC before you start it on the server:
two copies with the same Discord token both answer every button.

## 1. Install Docker and git

These steps add Docker's own package repository (it has the `docker compose` plugin; the distribution's own
`docker.io` package often doesn't). Set `DISTRO` to `debian` on Debian and Raspberry Pi OS, or `ubuntu` on
Ubuntu:

```bash
DISTRO=debian
```

```bash
sudo apt-get update && sudo apt-get install -y ca-certificates curl git
```

```bash
sudo install -m 0755 -d /etc/apt/keyrings && sudo curl -fsSL https://download.docker.com/linux/$DISTRO/gpg -o /etc/apt/keyrings/docker.asc && sudo chmod a+r /etc/apt/keyrings/docker.asc
```

```bash
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/$DISTRO $(. /etc/os-release && echo "${UBUNTU_CODENAME:-$VERSION_CODENAME}") stable" | sudo tee /etc/apt/sources.list.d/docker.list > /dev/null
```

```bash
sudo apt-get update && sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
```

Let your user run `docker` without `sudo`, then log out and back in:

```bash
sudo usermod -aG docker $USER
```

Check it works (`docker compose version` should print a version):

```bash
docker compose version
```

Docker starts by itself at boot on these systems. Other distributions: see
[Docker's install guide](https://docs.docker.com/engine/install/).

## 2. Get the code

```bash
git clone https://github.com/jehobo/osrs-clan-discord-bot.git ~/clanbot
```

## 3. Settings and key

Put `.env` and `secrets/service-account.json` in that folder, e.g. from your PC with
`scp .env <user>@<server>:~/clanbot/.env` (create `~/clanbot/secrets` first). Then lock them down. The container
runs as user ID 1000; if `id -u` prints `1000`:

```bash
chmod 600 ~/clanbot/.env ~/clanbot/secrets/service-account.json
```

(Otherwise use `chmod 644` for the key file so the container can read it.)

## 4. Start

Start the bot (the first build takes a few minutes), then follow the log until it says `Logged in as …`:

```bash
cd ~/clanbot && docker compose up -d --build
```

```bash
docker compose logs -f
```

(Ctrl+C stops following the log, not the bot.) The container restarts by itself after a crash or a reboot.

## 5. Updates and a second instance

Update with `git pull && docker compose up -d --build`; stop with `docker compose down`.

If you want a test bot next to the live one, give each its own folder, `.env`, `secrets/` and Discord bot application
(two copies may never share a token). `BOT_NAME` and `INSTANCE` in `.env` name the Docker project, image and container
(`<BOT_NAME>-<INSTANCE>`), so they never touch each other. Keep the live one on a release tag:

```bash
git fetch --tags && git checkout v1.4.0 && docker compose up -d --build
```
