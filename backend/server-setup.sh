#!/bin/sh
# First start on a server:   ./server-setup.sh api.example.com https://app.example.com
# The first value is this server's own address. The second is the website's address.
set -eu
cd "$(dirname "$0")"

if [ $# -ne 2 ]; then
	echo "Use: ./server-setup.sh api.example.com https://app.example.com" >&2
	exit 1
fi
case "$1" in
*[!a-zA-Z0-9.-]*)
	echo "The first value must be a plain name, without https://" >&2
	exit 1
	;;
esac
case "$2" in
https://*) ;;
*)
	echo "The second value must start with https://" >&2
	exit 1
	;;
esac
if [ -e .env ]; then
	echo "The file .env already exists, so setup was done before." >&2
	echo "Edit it if needed, then run: docker compose up -d --build" >&2
	exit 1
fi

random() {
	head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n'
}

umask 077
cat >.env <<END
COMPOSE_FILE=docker-compose.prod.yml
API_DOMAIN=$1
WEB_URL=$2
SECRET_KEY=$(random)
POSTGRES_PASSWORD=$(random)
S3_ACCESS_KEY=cloud-printing
S3_SECRET_KEY=$(random)

# Email. Until SMTP_HOST is filled in, sign-up links are written to the API's log.
SMTP_HOST=
SMTP_PORT=587
SMTP_USERNAME=
SMTP_PASSWORD=
MAIL_FROM=Cloud Printing <no-reply@$1>
END

docker compose up -d --build
echo
echo "Started. Open https://$1/docs in a minute, once the HTTPS certificate is ready."
