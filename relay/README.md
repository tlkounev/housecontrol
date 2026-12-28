# Push relay

Wakes phones with the Housecontrol app when their backend has a notification. **People who install Housecontrol do not need it:** it is run once,
by the author of the app, for all backends.

## Why it exists

Android lets an app sleep and only Google's service (Firebase Cloud Messaging) can wake it at once, without an icon staying in the status bar. Sending
through it needs the private key of the Firebase project the app is built with. That key cannot be in a public backend, so it is here.

```
backend --"wake these phones"--> relay --> Firebase --> phone --"what is new?"--> backend
```

The relay and Google learn only that a phone is to wake up. The text of a notification goes straight from the backend to the phone.
Without the relay everything works too, only the phone asks by itself, about every 15 minutes.

## API

`POST /v1/push` with `{"tokens": ["…"]}`, 20 addresses at most → `{"ok": 1, "gone": [], "limited": 0, "failed": 0}`; `gone` are addresses that do not
exist any more. `GET /health` → `{"ok": true}`.

Limits (in memory): 60 wake-ups an hour and 500 a day for a phone, 600 requests an hour for a client address. Nothing is stored or logged about phones.

## Setting it up

1. [Firebase console](https://console.firebase.google.com) → create a project (Analytics is not needed) → add an Android app with the package `eu.housecontrol.app`.
2. Copy four values from the offered `google-services.json` to [`android/firebase.properties`](../android/firebase.properties). They are a part of every
   APK, so they are not secret.
3. Project settings → *Service accounts* → *Generate new private key*. **This file is secret**: it belongs only to the relay, never to the repository.
4. Run the relay on an address reachable over HTTPS, with the content of that file in `FIREBASE_SERVICE_ACCOUNT` (or its path in
   `FIREBASE_SERVICE_ACCOUNT_FILE`):
   - **container:** `docker build -t housecontrol-relay relay && docker run -d -p 8080:8080 -v /path/firebase.json:/run/secrets/firebase.json:ro housecontrol-relay`,
     behind any reverse proxy or in any service that runs containers. The file must be readable for the user `node` (uid 1000). Behind a proxy set `CLIENT_IP_HEADER` to the header it puts the client's
     address in, otherwise all clients share one limit.
   - **functions:** `worker.js` for services with the Workers API (`wrangler.toml` is for Cloudflare Workers).
5. The backend uses the address in `backend/app/config.py`; another relay (an app built with another Firebase project): `PUSH_RELAY=https://…`

Tests: `npm test` (Node 20+, no dependencies).
