# Deploying and running MakeSetu

This is for whoever deploys MakeSetu and keeps it running. It covers the two environments, the background jobs and their schedule, health checks, error monitoring, backups and the restore drill. A launch checklist is at the end.

## Environments

| | Staging (test.makesetu.in) | Production |
|---|---|---|
| Compose file | `docker-compose.test.yml` | `docker-compose.prod.yml` |
| Env template | `.env.test.example` | `.env.prod.example` |
| Database | Bundled Postgres 16 container | Managed Postgres 16 (RDS) |
| Uploads | Local volume, served by nginx | S3 |
| Redis (jobs) | Bundled container | Managed (ElastiCache) |
| TLS | Cloudflare, then nginx with the origin certificate | Load balancer |
| E-invoicing | `mock` (made-up IRNs) | `none` until a GSP is connected |

Deploy or update either one with:

```sh
git pull
docker compose -f docker-compose.prod.yml up -d --build   # or docker-compose.test.yml
```

Every production start does the following, in this order:

1. Runs the pre-launch checks (`manage.py check --deploy`). Any Error stops the deploy.
2. Applies migrations.
3. Collects static files.
4. Starts gunicorn.

The image runs as an unprivileged user (uid 10001) and contains only the app's packages; the dev tools are in the dev image only.

## Services

| Service | What it does | How many |
|---|---|---|
| `web` | gunicorn: the site, the web app and the API | 1 or more |
| `worker` | Celery: emails, marketplace order PDFs, and the scheduled commands | 1 or more |
| `beat` | Celery beat: starts the scheduled commands on time | **Exactly 1.** Two would run every job twice. |

`worker` and `beat` need `CELERY_BROKER_URL`. Without a broker, emails and PDFs are handled inside the web request and nothing runs on a schedule. In that case, run the commands below from cron instead.

## Scheduled jobs

These are defined in `CELERY_BEAT_SCHEDULE` (core/settings.py). Times are Asia/Kolkata.

| When | Command | What |
|---|---|---|
| Every hour at :05 | `process_subscriptions` | Expiry reminders, renewals and retries, end of grace periods, stale checkouts |
| 07:00 daily | `send_rfq_digests` | RFQ digest emails for suppliers on basic alerts |
| 02:30 daily | `backup_database` | Database backup to S3 (only when `BACKUP_BUCKET` is set) |

A run is skipped if the previous run of the same command is still going. The lock lapses after an hour in case a worker died partway through.

If you're running without a broker, use these cron lines instead:

```
5 * * * *   cd /app && python manage.py process_subscriptions
0 7 * * *   cd /app && python manage.py send_rfq_digests
30 2 * * *  cd /app && python manage.py backup_database
```

## Health checks

| Path | Use it for | Checks |
|---|---|---|
| `/healthz` | Liveness: container restarts | Only that the process answers |
| `/readyz` | Readiness: load balancer target health, and after a deploy | Database answers and is fully migrated, cache works, Redis is up |

Both paths answer to any Host header over plain HTTP, because probes come by IP. `/readyz` returns 503 when something is wrong and says which check failed, never why. `/api/v1/health` and `/api/v1/health/ready` return the same answers through the API.

Point the load balancer's target health check at `/readyz`. Container health checks (Dockerfile and compose) use `/healthz`.

## Error monitoring

Set `SENTRY_DSN` to a Sentry project's DSN. Unhandled errors from web requests and background jobs are then reported, tagged with `SENTRY_ENVIRONMENT` (staging or production).

The following are never sent:
- Personal data, cookies, request bodies and query strings.
- Fields named like passwords, OTPs, tokens, GSTINs, PANs or bank details.

Set up an alert in Sentry for new issues.

## Backups

There are two layers:

1. **The managed database's own backups.** Turn on RDS automated backups with point-in-time recovery, keeping at least 7 days. This is the first thing to use if data needs to come back.
2. **`backup_database`, nightly.** This runs `pg_dump` in custom format and uploads the dump to `s3://$BACKUP_BUCKET/$BACKUP_PREFIX`. Uploads are encrypted, and backups older than `BACKUP_KEEP_DAYS` (default 30) are deleted. The newest backup is never deleted, however old it is. It's the off-site copy, and the only backup the staging stack has.

Use a dedicated bucket with versioning on and all public access blocked. The instance role needs `s3:PutObject`, `s3:GetObject`, `s3:ListBucket` and `s3:DeleteObject` on it.

To take a backup now:

```sh
docker compose -f docker-compose.prod.yml exec worker python manage.py backup_database
```

### The restore drill (monthly, and before launch)

A backup that has never been restored isn't a backup.

1. Create a scratch database on the same server, e.g. `makesetu_drill`.
2. Restore the latest backup into it:
   ```sh
   docker compose -f docker-compose.prod.yml exec worker \
     python manage.py restore_database --latest --into postgres://USER:PASS@HOST:5432/makesetu_drill
   ```
3. The command prints row counts for key tables: companies, memberships, items, POs, invoices, payments, jobs and audit events. Compare them with the live database. Last night's backup should be at or just under today's numbers.
4. Drop the scratch database, and note the date and how long the restore took.

`restore_database` refuses to restore over the database the app is using unless you pass `--overwrite-live`, so a drill can't wipe production.

### Restoring production for real

1. Try point-in-time recovery from the managed database's own backups first.
2. If you need a nightly dump instead:
   1. Stop `web`, `worker` and `beat`.
   2. Run `restore_database --key <the dump> --into "$DATABASE_URL" --overwrite-live`.
   3. Start the services again and check `/readyz`.
   4. Anything entered after that backup is gone, so tell the affected customers.

## Secrets

- Secrets live in `.env` on the server, or in the platform's secret store. They never go in git.
- The `.env.*.example` files must hold placeholders only.
- If a real secret has ever been committed, change it: a new `SECRET_KEY` (which signs everyone out), new database passwords, a new webhook secret. Removing it from the file doesn't remove it from git history.

## Launch checklist

Run `docker compose -f docker-compose.prod.yml run --rm web python manage.py check --deploy` and clear every Error. Each Warning below should be fixed or deliberately accepted.

- [ ] `DEBUG=False`, a fresh `SECRET_KEY`, the real `ALLOWED_HOSTS` and `CSRF_TRUSTED_ORIGINS`.
- [ ] HTTPS works on every page; then raise `SECURE_HSTS_SECONDS` to 31536000.
- [ ] Managed Postgres 16 with automated backups and point-in-time recovery on; `GUNICORN_WORKERS` × `GUNICORN_THREADS` is below its connection limit.
- [ ] S3 bucket for uploads; a separate bucket for `BACKUP_BUCKET`; the first backup has been taken and a restore drill done.
- [ ] Redis for `CELERY_BROKER_URL`; `worker` and exactly one `beat` are running.
- [ ] `SENTRY_DSN` is set; a test error shows up in Sentry; there's an alert for new issues.
- [ ] Amazon SES out of the sandbox, with the sending domain verified (SPF, DKIM); a sign-up OTP arrives.
- [ ] `BILLING_WEBHOOK_SECRET` is a fresh random value of at least 32 characters; a real payment gateway is connected before anyone is charged.
- [ ] `EINVOICE_PROVIDER=none` until a GSP adapter is written and tested against the GSP's sandbox; then switch to it.
- [ ] `GST_PROVIDER` is a real provider once its adapter is written (gst/services/providers/).
- [ ] `AUDIT_TRUSTED_PROXY_HOPS` equals the number of proxies in front of the app (one load balancer: 1).
- [ ] The load balancer checks `/readyz`, and something alerts when it fails.
