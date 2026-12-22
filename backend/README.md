# Cloud printing backend

The API and background worker of the cloud printing service. The Windows program and the
website, which come next, only talk to this API.

## Run it

You need [Docker](https://docs.docker.com/get-docker/).

```sh
cd backend
docker compose up --build
```

| Address | What it is |
| --- | --- |
| http://localhost:8000/docs | Every API endpoint |
| http://localhost:8025 | Emails the backend sends, such as the sign-up link |

`docker compose down` stops it. Add `-v` to also delete the local data.

## Try a print job without a printer

`tools/fake_agent.py` pretends to be a printer PC. It saves each print as a PDF in a folder.
It needs [uv](https://docs.astral.sh/uv/getting-started/installation/).

```sh
uv run python -m tools.fake_agent
```

It shows a pairing link. The website does not exist yet, so approve the code with
`POST /v1/pairings/{code}/approve` while signed in.

## Tests

The tests need PostgreSQL and Redis, which `docker compose up -d postgres redis` starts.

```sh
docker compose exec postgres createdb -U printing printing_test   # once
uv run pytest
uv run ruff check .
```

## How the code is organised

| File | Job |
| --- | --- |
| `app/routers/` | The endpoints, one file per subject |
| `app/deps.py` | Who is calling, and which printers they may use |
| `app/jobs.py` | The states of a print job and the allowed changes between them |
| `app/worker.py` | Checks files, ends stale jobs, deletes files |
| `app/convert.py` | Opens an uploaded file, in a separate limited process |
| `app/bus.py` | Wake-up messages and rate limits (Redis) |
| `app/models.py` | Database tables. After a change: `uv run alembic revision --autogenerate -m "..."` |

## Rules for clients

- **Website:** sign-in uses a cookie, so send requests with `credentials: "include"`. The site's
  address must be in `WEB_URL` or `EXTRA_ORIGINS`, and it must share a parent domain with the API
  (for example `app.example.com` and `api.example.com`).
- **Creating a job:** send an `Idempotency-Key` header with a new random value for each click on
  Print. Upload the file to the link in the answer, then call `/v1/jobs/{id}/uploaded`.
- **Printer PC:** get a successful answer to `printing` *before* sending anything to the printer.
  After a `claim_lost` answer, do not print. After a crash, report `needs_attention` for any job
  that may already have printed.
- **Live messages** on `/v1/live` are hints. After reconnecting, load the current state again.

## Run it on a server

`docker-compose.prod.yml` runs everything on one Linux server with Docker, and gets an HTTPS
certificate by itself. You need a domain name that points to the server, with ports 80 and 443
open and not used by another program.

```sh
sh server-setup.sh api.example.com https://app.example.com
```

The first value is the server's address and the second is the website's. The script writes the
passwords to `.env`, which only stays on the server, and starts everything.

| Task | Command, in this folder |
| --- | --- |
| Is everything running? | `docker compose ps -a` (`setup` should say `Exited (0)`) |
| Read the logs | `docker compose logs -f api worker` |
| Update after copying new code | `docker compose up -d --build` |
| Bring back a database copy | `docker compose exec -T backup sh -c 'pg_restore -h postgres -U printing -d printing --clean /backups/printing-Mon.dump'` |

Before real users:

- Fill in the email settings in `.env`, then run `docker compose up -d`. Without them, sign-up and
  password links are written to the API's log.
- Copy the `backups` folder and `.env` to another place regularly. The daily database copies are on
  the same server, so they do not help if the whole server is lost.

All settings are listed in `app/config.py`.
