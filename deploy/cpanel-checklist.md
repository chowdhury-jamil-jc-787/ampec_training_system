# cPanel / Passenger deployment

The target is a subdomain rooted at `/`, one cPanel VPS, one Django repository, MySQL, and no separate frontend server. This is not a cPanel installation performed remotely; your server's packages, quotas and configuration must be verified.

## 1. Prepare the hosting account

- Use a dedicated cPanel account or isolated Unix user if feasible. Verify `Setup Python App` (CloudLinux) or cPanel `Application Manager` is enabled and the correct Passenger module is installed.
- Choose Python 3.12 or 3.13. Confirm the server's MySQL version is supported by Django 5.2 (MySQL 8.0.11+; an actively supported MySQL release is strongly recommended). Confirm InnoDB and utf8mb4. MySQL is mandatory in production.
- Create a subdomain, e.g. `training.ampecportal.com`, using an empty dedicated document root. Enable AutoSSL and HTTPS. Do not expose the repository, `.env`, `seed_materials`, or private files as web directories.
- Extract the archive outside the web root, e.g. `/home/CPANEL_USER/ampec-training`. Configure Passenger to serve the app URL; the `public/` directory is intentionally empty. Use `passenger_wsgi.py` and entry point `application`. Do not point Apache's document root at the repository. Check through WHM that the subdomain cannot serve source code or backups.
- In cPanel MySQL Databases, create a database and dedicated database user; associate the user with the database. Use a strong password and actual cPanel-prefixed names. Never use the MySQL root account. Schema migration requires DDL permissions; consider a separate migration user and narrower runtime grants after validation.

## 2. Python application

In Setup Python App, choose the Python version, root `ampec-training`, subdomain, startup `passenger_wsgi.py`, entry point `application`, mode Production. The exact UI varies with the host. Activate the virtualenv shown by cPanel, then:

```bash
cd ~/ampec-training
cp deploy/production.env.example .env
chmod 600 .env
python -c 'import secrets; print(secrets.token_urlsafe(64))'
# Paste the generated key, database settings, SITE_URL, allowed hosts and SMTP values into .env.
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
mkdir -p tmp private_media
chmod 700 private_media tmp
python manage.py migrate
python manage.py setup_roles
python manage.py seed_materials
python manage.py createsuperuser
python manage.py collectstatic --noinput
python manage.py check --deploy
python manage.py makemigrations --check --dry-run
```

Use a lower-case administrator username (email is recommended). There is no hard-coded default account or password. Set a strong unique password in the prompt. The five seeded documents remain DRAFT until QA reviews them.

`mysqlclient` needs the Python development headers and MySQL/MariaDB client development libraries on the system if no compatible wheel is available. If pip reports build errors, install the matching packages through WHM/root or ask the hosting administrator; do not silently swap database drivers. WhiteNoise serves collected static CSS/JS only. It never serves private uploads.

Set `DJANGO_DEBUG=0` in production. The app requires a strong secret, explicit allowed hosts, an HTTPS SITE_URL and MySQL credentials. Keep `.env` outside the public root. `TRUST_PROXY_HTTPS=1` is only safe if the trusted proxy overwrites and strips client-supplied X-Forwarded-Proto. If redirect loops occur, fix proxy scheme configuration rather than disabling HTTPS permanently. HSTS subdomain/preload options are opt-in; enable only if the whole domain policy is verified.

## 3. Restart Passenger

Use cPanel's Restart button or `touch tmp/restart.txt` from the application directory. Browse HTTPS and sign in. Check the server and Passenger logs if a 500 occurs. Do not enable DEBUG on a public hostname.

## 4. Configure background delivery

- Fill SMTP host, port, sender, username and password. Confirm TLS or SSL (not both). Configure SPF, DKIM and DMARC for the sending domain. Test one invitation to a verified employee first.
- Add the jobs in `cron.example.txt`, replacing both the cPanel username and Python executable path with the actual virtualenv path. Cron is required for invitations, password setup/reset emails, reminders and queued exports. If `flock` is unavailable, use a supported single-instance scheduler; the database claims also protect against simultaneous jobs.
- Review Delivery centre. A sent job means the SMTP server accepted it or the now-ineligible recipient was skipped; it does not prove inbox delivery. SMTP delivery is at-least-once when a process crashes after sending but before committing the result. Monitor failures and retry deliberately.
- Set application `TIME_ZONE=Australia/Sydney` unless the QA team requests another zone. cPanel cron times use the server's own timezone.

## 5. Confirm security and functionality before using real accounts

Run `python manage.py test portal` in a dedicated test environment using the same MySQL version. Django creates a separate test database and may require CREATE/DROP permission; never test against live records. Run `python manage.py check --deploy`, `pip-audit -r requirements.txt` in a network-enabled review environment, and an independent security review. Rotate any temporary credentials. Verify that the public paths `/\.env`, `/seed_materials/manifest.json`, `/private_media/`, `/dev.sqlite3`, and `/manage.py` are not served (test the literal paths without the backslash).

Test HTTPS cookies, login throttling, the private PDF viewer, record ownership, role boundaries, SMTP and cron. Test MySQL indexes and query plans against your actual record volume. Ensure Apache/cPanel request body limits, timeout and upload quotas match `MAX_FILE_BYTES` (default 50 MiB) and that file uploads go through malware scanning before production publication. For heavy videos, use protected object storage or a server-assisted streaming implementation; this version downloads them rather than streaming adaptive video.

## 6. Backups and operations

- Back up MySQL and private media together, encrypted and off-server. Include config and migration state, but never package production secrets with the source ZIP. Test restore regularly. Do not rely solely on the same VPS disk.
- Rotate logs, clean old queued jobs/export artifacts under a QA-approved retention policy, monitor disk space, CPU/RAM, MySQL connection counts and Passenger worker limits. Never delete verified records or published revision evidence during ordinary housekeeping.
- A single VPS is a single point of failure. No one-million-concurrent-user guarantee is possible. Scale measured bottlenecks with more resources, dedicated MySQL/Redis or replicated app nodes later. The same application codebase can be retained. Use a staging VPS for realistic load tests, not the production portal.

Official reference: https://docs.cpanel.net/cpanel/software/application-manager/ and https://docs.djangoproject.com/en/5.2/howto/deployment/checklist/

## Version 2 fresh install
Use a new empty InnoDB database or a tested migration from a backed-up existing installation. Install all V2 dependencies (pypdf, Pillow, reportlab). Run `python manage.py migrate` and `python manage.py setup_roles`. Seeded PDFs are draft chapter courses; add approved questions, an exam paper and a certificate template before publishing. Run the V2 integration suite in staging. Review the Passenger upload/body size and request timeout for bounded PDF splitting. Restrict `private_media` outside the public document root. Back up both database and private files; establish orphan-file cleanup and audit retention policy. See `docs/VALIDATION.md` for the limits of the build-environment checks.
