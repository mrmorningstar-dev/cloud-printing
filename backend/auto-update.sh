#!/bin/sh
# Keeps the website and the backend on this server up to date. Every two minutes it looks for a new version
# on GitHub that passed all tests (the `release` branch), and installs it.
#
#   sudo sh auto-update.sh on       switch it on
#   sudo sh auto-update.sh off      switch it off
#   sh auto-update.sh run           check once, now
#
# What it did: journalctl -u cloud-printing-update
set -eu
cd "$(dirname "$0")"

UNIT=cloud-printing-update
BRANCH=release

fail() {
	echo "$1" >&2
	exit 1
}

switch_on() {
	[ "$(id -u)" = 0 ] || fail "Use: sudo sh auto-update.sh on"
	[ -e .env ] || fail "Run server-setup.sh first."
	folder=$(pwd)
	# Run as the owner of the code, never as root.
	user=$(stat -c %U .)
	runuser -u "$user" -- docker compose ps >/dev/null ||
		fail "The user $user cannot use Docker. Add it with: sudo usermod -aG docker $user"

	cat >/etc/systemd/system/$UNIT.service <<END
[Unit]
Description=Update the cloud printing backend
Wants=network-online.target
After=network-online.target docker.service

[Service]
Type=oneshot
User=$user
WorkingDirectory=$folder
ExecStart=/bin/sh $folder/auto-update.sh run
TimeoutStartSec=30min
END
	cat >/etc/systemd/system/$UNIT.timer <<END
[Unit]
Description=Look for updates of the cloud printing backend

[Timer]
OnBootSec=2min
OnUnitInactiveSec=2min

[Install]
WantedBy=timers.target
END
	systemctl daemon-reload
	systemctl enable --now $UNIT.timer
	systemctl start $UNIT.service || fail "The first check failed. See: journalctl -u $UNIT"
	echo "Automatic updates are on."
}

switch_off() {
	[ "$(id -u)" = 0 ] || fail "Use: sudo sh auto-update.sh off"
	systemctl disable --now $UNIT.timer
	echo "Automatic updates are off."
}

healthy() {
	for _ in $(seq 30); do
		docker compose exec -T api python -c \
			"import urllib.request as r; r.urlopen('http://127.0.0.1:8000/readyz', timeout=3)" 2>/dev/null && return
		sleep 2
	done
	return 1
}

run() {
	git fetch --quiet origin $BRANCH
	new=$(git rev-parse FETCH_HEAD)
	old=$(cat .deployed 2>/dev/null || git rev-parse HEAD)
	[ "$new" != "$(cat .deployed 2>/dev/null)" ] || return 0
	# After a failure, wait an hour before trying the same version again.
	if [ "$(cat .update-failed 2>/dev/null)" = "$new" ] && [ -n "$(find .update-failed -mmin -60)" ]; then
		return 0
	fi

	echo "Updating to $(git log -1 --format='%h %s' "$new")"
	echo "$new" >.update-failed
	# Stops here, and changes nothing, if someone edited the code on this server.
	git merge --quiet --ff-only "$new"

	if [ -e .deployed ] && git diff --quiet "$old" "$new" -- . ../web ../windows; then
		echo "Nothing changed for the server."
	else
		# The running version keeps working until the new one is built.
		docker compose build --quiet
		docker compose exec -T backup sh -c \
			'umask 077; pg_dump -h postgres -U printing -Fc printing -f /backups/before-update.dump'
		docker compose up -d --quiet-pull
		git diff --quiet "$old" "$new" -- Caddyfile || docker compose restart caddy
		healthy || fail "The new version does not answer. See: docker compose logs api setup"
		# Remove the replaced images of this project only, never those of other services.
		docker image prune -f --filter label=com.docker.compose.project=cloud-printing >/dev/null
		echo "Updated."
	fi
	rm -f .update-failed
	echo "$new" >.deployed
}

case "${1:-}" in
on) switch_on ;;
off) switch_off ;;
run) run ;;
*) fail "Use: sudo sh auto-update.sh on | off, or: sh auto-update.sh run" ;;
esac
