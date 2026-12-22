#!/bin/sh
# First start on a server. Choose one:
#
#   sh server-setup.sh tailscale
#       The server already uses Tailscale. No domain or open ports are needed.
#
#   sh server-setup.sh api.example.com https://app.example.com
#       The server has its own domain, with ports 80 and 443 open. The first value is
#       this server's address, and the second is the website's.
set -eu
cd "$(dirname "$0")"

fail() {
	echo "$1" >&2
	exit 1
}

LOCAL_PORT=8200
if [ "${1:-}" = tailscale ]; then
	name=$(tailscale status --json | sed -n 's/^ *"DNSName": *"\([^"]*\)\.".*/\1/p' | head -n 1)
	[ -n "$name" ] || fail "Could not read this server's Tailscale name. Is MagicDNS switched on?"
	files=docker-compose.prod.yml:docker-compose.tailscale.yml
	# 8443 is one of the ports that Tailscale can also open to the internet later.
	api=$name:8443
	web=http://localhost:3000
elif [ $# -eq 2 ]; then
	case "$1" in *[!a-zA-Z0-9.-]*) fail "The first value must be a plain name, without https://" ;; esac
	case "$2" in https://*) ;; *) fail "The second value must start with https://" ;; esac
	files=docker-compose.prod.yml
	api=$1
	web=$2
else
	fail "Use: sh server-setup.sh tailscale
 or: sh server-setup.sh api.example.com https://app.example.com"
fi
[ ! -e .env ] || fail "The file .env already exists, so setup was done before.
Edit it if needed, then run: docker compose up -d --build"

random() {
	head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n'
}

umask 077
cat >.env <<END
COMPOSE_FILE=$files
API_DOMAIN=$api
WEB_URL=$web
LOCAL_PORT=$LOCAL_PORT
SECRET_KEY=$(random)
POSTGRES_PASSWORD=$(random)
S3_ACCESS_KEY=cloud-printing
S3_SECRET_KEY=$(random)

# Email. Until SMTP_HOST is filled in, sign-up links are written to the API's log.
SMTP_HOST=
SMTP_PORT=587
SMTP_USERNAME=
SMTP_PASSWORD=
MAIL_FROM=Cloud Printing <no-reply@${api%:*}>
END

docker compose up -d --build
echo
if [ "$1" = tailscale ]; then
	echo "Started. Now give it an address with:"
	echo "  sudo tailscale serve --bg --https=8443 http://127.0.0.1:$LOCAL_PORT"
	echo "Then open https://$api/docs"
else
	echo "Started. Open https://$api/docs in a minute, once the HTTPS certificate is ready."
fi
