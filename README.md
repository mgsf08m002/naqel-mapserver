# GeoTrak Maps

GeoTrak Maps is a Django and MapLibre editor for the Riyadh road network.
The sibling `geo_infra` project runs PostGIS, Martin and Nginx.

## Local development

Run these commands from the GeoTrak Maps directory after configuring each project's local `.env` file.

```bash
(cd ../geo_infra && docker compose up -d) && docker compose up -d --build
```

Open [GeoTrak Maps](http://localhost:8000/). The development container mounts the source directory for live editing.

## Configuration

Keep local `.env` and production `.env.prod` files outside Git. These values must match across projects.

| GeoTrak Maps | Shared infrastructure |
| --- | --- |
| `DB_PASSWORD` and `RIYADH_ROADS_DB_PASSWORD` | `GEOTRAK_DB_PASSWORD` |
| `TILE_AUTH_SHARED_SECRET` | `TILE_AUTH_SHARED_SECRET` |

The root `VERSION` file controls the displayed version, static asset cache keys and release banners.
Set `GEOTRAK_APP_VERSION` to override it. Optional banners live at
`static/images/whats-new/<version>-en.png` and `static/images/whats-new/<version>-ar.png`.

## Accounts and access

People sign in with their email. New accounts start with a temporary password that must be replaced at first sign-in.

| Role | Can do |
| --- | --- |
| Editor | Edit the map. Changes wait for review. |
| Manager | Edit the map directly and review pending changes. |
| System administrator | Everything a manager can do, plus users, permissions and password requests. |

Layer upload and My Edits are switched on per manager or editor. Every access rule is in `auth/access.py`: guard each new page with `portal_page` and each new API with `portal_api`. A test fails if a route is left open.

Accounts with edits, reviews or uploaded layers can be deactivated but not deleted. Nobody can reset a system administrator's password in the app. Do it on the server:

```bash
docker exec -it GeoTrak_Maps python manage.py changepassword <email>
```

## Production deploy (GitHub Actions)

Use **Actions → Deploy to production → Run workflow** on `main` after pushing. Pushes alone never deploy.
The runner verifies the release first. The VPS serializes deployments with `flock`, checks for local edits, and rejects a stale workflow SHA.
The SSH host key is pinned under the alias `geo-production`. Verify a replacement key independently before changing the pin.
Keep all three deployments on the same VPS with access to the same lock file in `/var/lock`.

The runner builds the app and runs Django tests on disposable PostGIS. On the VPS, the previous image is tagged before rebuilding. Pending migrations trigger a database backup in the shared infrastructure backups directory. Failed readiness checks restore the previous image when available. Keep migrations backward compatible. Review schema recovery separately and never restore a dump over new writes without a recovery plan.

An HTTP error fails readiness. GeoTrak must serve the homepage and login, while GeoLayers must redirect to its own login page and serve it successfully. Review the Actions log for the revision and probe results.

### Required GitHub Actions secrets

Configure these values under **Settings → Secrets and variables → Actions**.

| Secret | Meaning |
| --- | --- |
| `DEPLOY_HOST` | VPS hostname or IP |
| `DEPLOY_USER` | SSH user |
| `DEPLOY_SSH_KEY` | Private key (full PEM) that can SSH as that user |
| `DEPLOY_PATH` | Absolute path to this repo clone on the VPS (e.g. `/root/Naqel-Server/geotrak-maps`) |
| `DEPLOY_SSH_PORT` | Optional, defaults to `22` if unset |

The VPS clone must be able to `git fetch origin main` non-interactively. Shared infra (`geo_infra`) and GeoLayers have their own Deploy workflows.
