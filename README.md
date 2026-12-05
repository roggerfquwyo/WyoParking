# WyoParking — Django parking monitoring MVP

A local-first starter application using Django + SQLite, Django Channels/WebSockets, Leaflet/OpenStreetMap, D3.js, and Bootstrap. It includes organization registration and approval, organization dashboards, a parking-lot editor, public nearby search, public map view, and a Python agent API.

## Features and important implementation choices

- A custom email-based Django user model. Organizations are pending and inactive until the super administrator approves them.
- A parking lot belongs to one organization; each lot has camera URL, center and optional rectangle corners; each polygon stores normalized video points, geographic map points, and an `occupied` boolean. `false` is green and `true` is red; both use 40% fill opacity.
- Browser dashboards receive area-state updates over Channels WebSockets. Local setup uses an in-memory channel layer. For multiple workers/production, configure Redis (example in `settings.py`).
- Public endpoints intentionally do not return camera URLs. Camera feeds can be sensitive. Do not place camera credentials in public URLs.
- The Python agent uses a bearer token, a snapshot endpoint, a change-feed endpoint, and an area-state update endpoint. It polls the change feed asynchronously with `aiohttp`; the web dashboards use WebSockets. This is intentionally simple for a starter, not a durable event queue.
- Leaflet/Nominatim/OSM and Bootstrap/D3 are loaded from public CDNs. The map search uses Nominatim's public endpoint: follow its usage policy and add an appropriate proxy/rate limiting before public deployment.

## Local installation (Windows PowerShell)

1. Install Python 3.11 or 3.12. Extract the project ZIP and open PowerShell in the extracted `parking_project` folder.
2. Create and activate a virtual environment:

   ```powershell
   py -3.12 -m venv .venv
   .\.venv\Scripts\Activate.ps1
   python -m pip install --upgrade pip
   pip install -r requirements.txt
   ```

3. Create the database tables:

   ```powershell
   python manage.py makemigrations core
   python manage.py migrate
   python manage.py createsuperuser
   ```

   Use your own email as the superuser username/email when prompted. The superuser is the platform administrator.

4. Start the development server:

   ```powershell
   python manage.py runserver
   ```

5. Open `http://127.0.0.1:8000/`. Use `http://127.0.0.1:8000/django-admin/` for Django's built-in admin.
6. Open `/register/` to submit an organization request. Sign in as the superuser, open `/super-admin/`, and approve it. **For this MVP, account password provisioning is manual:** open Django admin → Users, choose the approved organization, and use the password-change workflow / Django admin user form to set a password. A production system should email a one-time password-setup link instead of having an administrator set or share passwords.
7. Sign in as the organization email/password. Add a parking lot from the dashboard, enter a camera stream URL and search for the parking location. Draw polygons over the video preview, adjust their map footprint, and save.
8. Public visitors can use `/explore/`; browser geolocation must be allowed. Organizations only appear in nearby search if at least one lot has coordinates.

## Run the Python monitoring agent

Generate a token while signed in to the organization dashboard using **Generate agent token**. Copy it immediately; it is shown only once. In another PowerShell terminal:

```powershell
$env:PARKSCOPE_URL = "http://127.0.0.1:8000"
$env:PARKSCOPE_TOKEN = "paste-token-here"
python .\agent\parking_agent.py --snapshot
python .\agent\parking_agent.py --poll-seconds 3
```

To set an area's state (replace `12` with a real area ID):

```powershell
python .\agent\parking_agent.py --set-area 12 --occupied true
python .\agent\parking_agent.py --set-area 12 --occupied false
```

The initial snapshot includes the camera URLs and polygons for the token's organization. The change feed returns updated parking-lot configurations. The `occupied` API validates that an area belongs to the same organization as the agent token.

## API summary

- `GET /api/agent/snapshot/` — authenticated by `Authorization: Bearer <token>`; all lots, camera URLs and areas for the organization.
- `GET /api/agent/events/?since=<ISO timestamp>` — authenticated change feed for configuration updates.
- `POST /api/agent/area/<area_id>/state/` — JSON `{"occupied": true}` or `false`; publishes a WebSocket update.
- `GET /ws/org/<organization_id>/` — browser WebSocket updates. Public consumers receive status and map data only; camera URLs are not broadcast.
- `GET /api/nearby/?lat=<latitude>&lng=<longitude>` — three closest organizations with geolocated lots.
- `GET /api/organization/<id>/lots/` — public map geometry and state; excludes camera URLs.

## Before deploying publicly — required hardening

This is a starter project, not a production-ready security review. Use HTTPS, a strong `DJANGO_SECRET_KEY`, `DEBUG=0`, restricted `ALLOWED_HOSTS`, secure cookies, rate limiting, email verification and password-setup links. Add audit logs and a durable outbox/change log so lot deletions are delivered reliably to agents; the starter feed cannot reliably report deletions across restarts. Use Redis for Channels with multiple workers. Consider moving from SQLite to PostgreSQL for concurrent updates. Validate polygon point counts/ranges and camera URLs, prevent SSRF if the server ever fetches user-supplied camera URLs, restrict camera streams to authorized viewers, and configure a production-grade camera proxy or supported HLS/WebRTC player as needed. The browser cannot display every RTSP/IP-camera URL directly; most RTSP streams require a gateway to HLS/WebRTC/MJPEG.

## Known MVP limitations

The video overlay and geographic map polygons are linked by their area ID and deletion is synchronized. New video polygons are initially projected approximately around the current map center; the administrator must adjust the map footprint to georeference it. For precise editor-grade vertex dragging on both surfaces, add Leaflet.Editable/Leaflet-Geoman and D3 drag handles. Camera preview compatibility depends on the stream type and CORS/server settings. Add an email-based password setup workflow before real customers use the system.
