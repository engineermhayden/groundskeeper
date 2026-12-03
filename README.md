# Groundskeeper v2

Run the property-management workstation at **http://127.0.0.1:8080/**. It needs Python 3.12 with the packages in [requirements.txt](requirements.txt) and an ordinary local PostgreSQL database. The application, Django admin, private downloads and WebSockets share this origin.

## Ubuntu 24 quick start

From the checkout, activate the workstation's Python environment. If required packages are missing, install them from a wheelhouse prepared for the workstation's Python version, OS and architecture. Include transitive dependencies. To keep existing system packages available in a new environment:

```bash
python3 -m venv --system-site-packages .venv
. .venv/bin/activate
python -m pip install --no-index --find-links /path/to/wheelhouse -r requirements.txt
```

The defaults use database and role `groundskeeper` on `127.0.0.1:5432`. Set the connection in the shell or in a local `.env` using [.env.example](.env.example). A Unix socket directory such as `/var/run/postgresql` also works. Supply the database password through a private `~/.pgpass` file (mode 0600) or local configuration.

```bash
python native.py setup
python native.py start
```

Open the [landing page](http://127.0.0.1:8080/), [sign in](http://127.0.0.1:8080/auth/login/), or open the [admin](http://127.0.0.1:8080/admin/). Ctrl-C stops the server and scheduler together. Setup applies committed migrations, collects static files, and seeds roles, plans and accounts. Running it again preserves account passwords.

| Seeded login | Initial password in private `data/.native-secrets` |
|---|---|
| `admin@groundskeeper.test` | `DJANGO_SUPERUSER_PASSWORD` |
| `manager@costello.test` | `DEMO_MANAGER_PASSWORD` |
| `tech@costello.test` | `DEMO_TECH_PASSWORD` |

Setup creates the private file once. Shell variables override `.env`, which overrides generated defaults. An existing installation keeps its Django signing key and account passwords. The generated passwords apply to newly created accounts. Open the private file locally to view them.

## Local operation

- Uvicorn runs one Channels ASGI process. WhiteNoise serves collected files under `/static/`. Durable maintenance intervals run inside that process so job notifications reach existing WebSockets. Recurring maintenance scans hourly, subscription reconciliation every five minutes, and health checks every two minutes. Job effects and the next due time commit together.
- Uploads use private filesystem storage under `data/media/`. Set `MEDIA_ROOT` to choose a persistent location. The upload form finalizes bytes, metadata, and image previews in one request with a 200 MiB request limit. Each download checks the user's access. Back up the database, media folder and local configuration together.
- Activation and reset messages are inspectable in `data/email/`. Open their links on the workstation. Local subscriptions, plan prices, invoice records and waitlist entries remain available. Stripe checkout and SMS delivery are unavailable offline.
- CSS, JavaScript, icons and charts ship in the checkout. Node is optional. With a populated npm cache, rebuild the stylesheet using `cd tailwind && npm ci --offline --no-audit --no-fund && npm run build`. Run setup and restart to serve the new files.

## Database provisioning

If an application role/database hasn't already been provided, a PostgreSQL administrator can run the following once. These commands prompt for the role password and make that role the database owner. Normal setup and operation run as the workstation user.

```bash
createuser --pwprompt groundskeeper
createdb --owner=groundskeeper groundskeeper
```

See the [upgrade and verification notes](docs/NATIVE_VERIFICATION.md) before migrating an existing database or object store. They include test commands, observed results and machine-specific verification limits.
