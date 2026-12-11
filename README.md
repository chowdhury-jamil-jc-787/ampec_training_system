# Ampec Learning 3.0 - Precision

Fresh-install, single-repository Django training and competency workspace for cPanel Passenger and MySQL. No Node server, npm build, React bundle, runtime CDN or WebGL library required. The interface uses an industrial connector rendered from real 3D geometry with native WebGL, a live CPU canvas fallback, and a static SVG fallback only if both are unavailable. It includes Ampec branding, a right-hand desktop login form, a centered request-bound page loader, partial navigation, dark/light themes and mobile table-to-card layouts.

## Install on Windows (PowerShell)

Extract the ZIP, enter the `ampec_learning_v3` folder containing `manage.py`:

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python setup_local.py
```

Create a **new empty MySQL database** and database user in cPanel, grant database privileges, and edit `.env`:

```dotenv
DJANGO_DEBUG=1
# Keep the randomly generated DJANGO_SECRET_KEY already in .env
DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1
SITE_URL=http://127.0.0.1:8000
DB_ENGINE=mysql
DB_NAME=your_new_database
DB_USER=your_database_user
DB_PASSWORD=your_new_strong_password
DB_HOST=your_mysql_server_hostname
DB_PORT=3306
TIME_ZONE=Australia/Sydney
EMAIL_BACKEND=django.core.mail.backends.console.EmailBackend
DEFAULT_FROM_EMAIL=training@example.com
```

Use `localhost` for MySQL on the same machine. Remote connections need a permitted IP and firewall rules; do not expose MySQL to everyone. Prefer a private tunnel or TLS for remote connections. Use new credentials rather than the credentials previously shared in chat. The database connection explicitly selects InnoDB and strict SQL mode. Do not reuse a partially migrated schema. If you want a local-only SQLite sandbox, keep `DB_ENGINE=sqlite` and install `requirements-dev.txt` instead. Never use SQLite in production.

```powershell
python manage.py check
python manage.py migrate
python manage.py setup_roles
python manage.py seed_materials
python manage.py createsuperuser
python manage.py runserver
```

Open http://127.0.0.1:8000 and use the administrator credentials you created. There is no default administrator password. The five supplied training documents are imported as **drafts**, with chapters of three PDF pages (configurable when uploading new PDFs). There are no invented published assessments or approved certificates. Create a test employee and test course before using actual data.

## Administrator workflow

1. Create departments and employees. On employee creation/edit, select **Direct password**, **Email invitation**, or profile-only. Supply a strong password if using direct setup. Usernames are email addresses for employee accounts.
2. Open Training library, create a course and draft revision. Upload a PDF, select 1–30 pages per chapter; the PDF is split physically into private PDFs, labelled Chapter 1, Chapter 2, etc. Rename chapters as needed. This is page-range splitting, not AI semantic detection. Each upload appends chapters; delete unwanted draft chapters or replace the draft if necessary.
3. Open each chapter, add questions (single choice, multiple choice, true/false, written). Configure correct options, marks, pass score and attempt limits. Online exams are built from the question builder, not automatically extracted from the exam paper.
4. Upload the exam paper PDF and certificate template PDF under publication requirements. The exam paper is private QA evidence. Every chapter must contain questions, and both documents must be present before a chapter-based revision can publish. This fresh release publishes chapter-based courses only. The old non-chapter completion paths remain for compatible historical records.
5. Publish the revision and assign to selected employees/department/all active employees. Published content is locked; create new revisions for changes.
6. Open Assessment centre to review written answers and enter marks and feedback. Reviewers cannot grade their own assessment. Objective-only chapters are graded immediately; mixed chapters preserve objective marks while awaiting written marks. A failed chapter can be retaken within the attempt limit; the next chapter remains locked until passing.
7. A Training Record is created transactionally after all required chapters pass. An employee can download the approved certificate template plus a personalised completion page. An authorised admin can upload the individual's signed PDF certificate after successful completion, replacing the generated download. This is not a third-party digital signature or a certification of Level 5 competence. Use an approved signed certificate PDF for non-Latin typography where needed.
8. Roles & permissions and Accounts are custom workspace pages. The stock Django admin URL is not exposed. Superusers can manage roles and irreversible deletions; standard QA users have scoped management permissions.
9. Profile menu supports name, avatar, phone number, birthday, blood group, and password change. Sensitive profile information is private to the user and authorised managers. Make sensitive fields optional and apply your organisation's privacy rules.
10. Use Training records, competency matrix, certificates/licences, Excel imports/exports, delivery centre and audit log. Historical workbook data is not silently treated as online assessment evidence. The original employee workbook is not bundled.

## Employee workflow

Sign in with email and password (or use the invitation link to set up a password). Open My training, start the assignment, open the current chapter PDF, confirm reading, complete its exam, and pass to unlock the next chapter. Written questions wait for independent review; results and feedback appear in the course player. After passing every chapter, the training date is recorded and the certificate becomes available. Employees may update their own profile and password. Other employees' materials, grades and records are inaccessible without explicit authorisation.

## Deletion policy

Superusers have explicit confirmation controls for employees, accounts, departments, courses, revisions, draft content/questions/chapters, assignments, training records, attempts, competencies, certificates, exports, roles, delivery and audit records. Type `DELETE` to confirm. Removing a completed record/attempt also removes its entire linked assignment and evidence to preserve consistency; read the confirmation carefully. Active jobs, the current superuser, other superusers and the default Employee role are protected. Published chapter content cannot be removed individually: retire or remove the entire revision. Clearing audit records leaves a fresh deletion audit event. Backup before deleting. Associated private files are scheduled for cleanup after database commit. A failed upload or interrupted cleanup can leave orphaned files: configure an offline retention/cleanup procedure. Audit records are not tamper-proof against privileged database or application administrators.

## Local email and reminders

Console backend prints emails rather than sending them. Use another terminal with activated virtualenv:

```powershell
python manage.py process_jobs
python manage.py schedule_training
python manage.py process_jobs
```

Copy the actual setup link from the console for local testing. Set SMTP and SITE_URL appropriately for actual invitations. Do not send invitations to real people from a development environment.

## Production (cPanel / Passenger)

Read `deploy/cpanel-checklist.md` and `deploy/production.env.example`. Use Python 3.12/3.13, a new MySQL database with InnoDB, fresh secrets, HTTPS, DEBUG=0, explicit hosts and SMTP. Keep application source and private files outside the public document root. Passenger startup `passenger_wsgi.py`, entry point `application`. Install `requirements.txt`, run migrations/roles/seed/superuser, then `python manage.py collectstatic --noinput` and `python manage.py check --deploy`. Restart Passenger through cPanel. Configure cron from `deploy/cron.example.txt` for background jobs. Configure upload and Passenger request limits for PDF files (default 50 MiB / 250 pages / 100 chapters). Larger inputs require explicit limit and capacity review. Original PDFs are processed synchronously when uploaded; other page requests should not depend on this work. For large PDFs, use a dedicated worker or lower the upload limit.

## Performance and testing

Django templates and locally served static assets keep the client bundle small. Cursor-paged table data, lazy-loading PDF frames, aggregated statistics (staff dashboard cached for 15 seconds), private streamed file delivery, compressed/static cache assets, database job queue and visibility-aware 3D animation reduce overhead. Optional Redis (`pip install redis`, set `CACHE_URL`) can improve cache sharing. Database-backed sessions remain shared across Passenger workers. The actual achievable load depends on your VPS resources, DB and workload; one million concurrent users on one VPS has not been demonstrated.

Run integration tests before live use (use a separate test DB with create/drop privileges or a local SQLite development environment):

```powershell
python manage.py test portal tests
python manage.py makemigrations --check --dry-run
python manage.py check --deploy
```

See `docs/VALIDATION.md` for what has been verified and what remains. This is a fresh development release; not a penetration-tested or load-certified enterprise deployment. Test all core workflows including migration, roles, upload, publish, chapter lock, MCQ, manual marking, certificate, deletion, and real SMTP in staging before using production data.
