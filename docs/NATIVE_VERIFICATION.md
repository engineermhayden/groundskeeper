# Native migration and verification

## Existing installations

1. Stop writes, the old workers, and Beat. Have the database administrator make a disposable local snapshot clone on a PostgreSQL host with the original extensions. For a logical copy, use the original schema and exclude credential and response rows with `pg_dump --format=custom --exclude-table-data=public.ai_aikey --exclude-table-data=public.ai_airesponse`. Retain the original database, object store, uploaded files and Django signing key. Point this checkout at the clone using its local socket or loopback address.
2. Review the old schedules on the clone. The query below lists task identifiers and state without reading task arguments or secrets. The native migration imports the three surviving application interval jobs, their enabled state, last-run-derived due times, start times, expiration and one-off state. An enabled customization of these jobs with arguments or a non-interval schedule needs conversion before migration. Unrelated Beat rows stay in the old tables. The native process executes only its three named tasks.
3. Run `python manage.py migrate`. Forward migrations drop dedicated credential/response and usage-alert tables and retire their seeded permissions, plan entitlements and schedules. Credential removal operates on schema without decrypting stored values. Keep any existing Django signing key for sessions and account links.
4. The coordinate conversion runs on the clone while PostGIS is still available. It converts property location, shift clock-in/out, mileage start/end and route to JSON coordinates. Each pair is longitude then latitude in WGS84 degrees. Mileage continues to use the recorded distance in miles and the reference rate in cents per mile. Fresh installs create JSON columns directly under the original migration names. Existing migration records stay in place.
5. Compare row counts and representative coordinates, route order, invoices and media metadata to the backup. Have the DBA retire PostGIS on the **converted clone** using `DROP EXTENSION postgis RESTRICT`. If other objects depend on the extension, inventory those dependencies before continuing. After removal, export the clone with `pg_dump --format=custom --file=converted.dump CLONE_DB` and restore into an empty database owned by the application role using `pg_restore --exit-on-error --no-owner --no-acl --dbname=DEST_DB converted.dump`. Check the restored data before switching the workstation configuration.
6. Point `MEDIA_ROOT` at the existing local storage tree, or copy its contents with the original relative filenames. This includes organization logos, work-order uploads, message attachments and previews. List any object-store assets with the second query below. Export those objects by bucket and key using the old installation's authorized storage tools. On the clone, put verified bytes under unique relative paths in the private root, set each matching asset's `file` and `storage_backend='local'`, and set `thumbnail_key` to its exported local preview if available. Compare byte counts and checksums before switching a row. Retain the asset IDs, associations, version links and original filenames. Incomplete multipart uploads need the original upload to be completed or resubmitted. User-supplied external URLs require a local copy to display offline.
7. Run `python native.py setup` on the restored workstation, then `python native.py start`. Verify the same users, roles, invoices, property coordinates and authorized downloads before retiring the original installation.

```sql
SELECT name, task, enabled, last_run_at
FROM django_celery_beat_periodictask ORDER BY name;

SELECT id, organization_id, bucket, storage_key, file, thumbnail_key,
       original_filename, file_size, upload_status
FROM medialib_mediaasset WHERE storage_backend = 's3' ORDER BY id;
```

If the old deployment configured the default file storage itself to use a bucket, export the ordinary FileField paths for logos and attachments from that bucket too. The default storage for these fields uses the same relative names in the native private directory.

## Machine and dependencies

Development checks ran on **Windows 11 Home, x64, Python 3.12.10**. Runtime packages installed successfully in a clean virtual environment from the local pip cache using `--no-index`. The tested direct runtime pins are Django 5.1.3, DRF 3.15.2, django-filter 24.3, django-cors-headers 4.3.1, Channels 4.2.0, Uvicorn 0.35.0, websockets 15.0.1, psycopg2-binary 2.9.11, Pillow 11.3.0, WhiteNoise 6.12.0 and python-dotenv 1.0.1. Tests used pytest 8.3.3 and pytest-django 4.9.0. The optional CSS rebuild used Node 26.13.1 and Tailwind 3.4.19 with `npm ci --offline`.

This machine had no local PostgreSQL service, server binaries or Ubuntu workstation. The configured PostgreSQL driver received a connection refusal at `127.0.0.1:5432`. Portable workflow checks used temporary, external test settings selecting a disposable SQLite database. The shipped native configuration uses PostgreSQL. Ubuntu requires its own compatible wheels, including wheels for compiled packages such as Pillow and the PostgreSQL driver.

## Reproduce on Ubuntu

Have the DBA provision three disposable databases named `groundskeeper_acceptance`, `test_groundskeeper_acceptance` and `groundskeeper_upgrade_check`, all owned by the application role. Use an empty database for the upgrade rehearsal. Run these commands with the virtual environment active and the database connection configured as described in the README.

```bash
python -m pip install --no-index --find-links /path/to/wheelhouse -r requirements-dev.txt
export POSTGRES_DB=groundskeeper_acceptance
python native.py setup
python native.py setup
python manage.py makemigrations --check --dry-run
python -m pytest --reuse-db
POSTGRES_DB=groundskeeper_upgrade_check python -m tests.verify_upgrade
python native.py start
```

To confirm the target database is plain PostgreSQL, use `python manage.py dbshell` and run `SELECT current_database(), extname FROM pg_extension ORDER BY extname;`. The standard `plpgsql` extension is expected. The upgrade rehearsal creates the pre-removal business and credential schema from committed migrations, inserts a synthetic credential and invoice, and exercises the used database-scheduler columns. It refuses a populated database.

## Observed results

| Check | Result | Evidence |
|---|---|---|
| Fresh setup and rerun | Pass on SQLite | All application migrations applied. The second setup created zero reference rows and preserved user IDs and password hashes. Seeded login succeeded. `makemigrations --check --dry-run` reported no changes. |
| HTTP and assets | Pass | Headless Chrome signed in on port 8080. The landing page, Django admin login, `/healthz/`, application CSS/JS and admin CSS returned the expected content and MIME types. |
| Formerly assisted workflow | Pass | Used the Accounting form to create a receipt expense for $12.34 and retrieved the saved 1,234 cents via the API. Browser testing uncovered and fixed an empty property selector when the form opened during page load, and incorrect nulls for blank text fields. |
| Private media | Pass | Chrome uploaded known bytes through the library file control and downloaded identical bytes after server restart. The second tenant received 404, anonymous download was denied, and the raw media path returned 404. Regression tests cover same-name versions, thumbnails, interrupted finalization and root containment. |
| Live events and isolation | Pass | An authenticated browser received its work-order comment and a subscription downgrade notification from the scheduler. A second tenant's work-order handshake returned 403 and its authorized personal notification socket received neither event. |
| Background work and restart | Pass on SQLite | A due maintenance schedule generated one work order, advanced its due time, and kept the count at one across restart. A local health snapshot was healthy. The subscription notification count also stayed stable. PostgreSQL row-lock contention still needs a PostgreSQL run. |
| Product removal and billing | Pass on SQLite | Retired URLs failed resolution. Public billing serializer fields, local checkout, the ordinary Stripe price payload and subscription mapping were tested. Upgrade rehearsal removed the synthetic credential storage and retired task rows, preserved a paid invoice amount and custom plan limits, and imported a seven-minute interval. |
| Offline execution | Pass | Chrome used a loopback-only proxy arrangement. The Python verification environment denied outbound DNS and socket connections. The monitored workflows made zero external requests. Offline checkout returned 503 and both activation and reset links from local email worked. |
| Regression suite | Pass on SQLite | `python -m pytest` with the temporary database setting passed 49 tests. The clean runtime environment had no Google provider package. |
| Ubuntu, PostgreSQL and existing PostGIS conversion | Unverified | Run the commands above against host-managed PostgreSQL. The existing spatial conversion also needs a disposable PostGIS clone containing representative old rows. |

The remaining source references to retired features are in migration history, the migration-only application label, the exact static-file cleanup list, and removal tests. The npm lock also contains a maintainer funding URL ending in `/sponsors/ai`. It belongs to CSS tooling. The user-supplied implementation prompt records the original instructions.
