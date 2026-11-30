# WhatsApp alerts

A burst at 2 AM reaches a phone, not an inbox. FileGuard can send the two alerts that cannot wait -
a ransomware burst and a signal that stands on its own (shadow copies deleted, a known ransomware
extension, a decoy file opened) - to a WhatsApp number as well as to email.

It ships **off**. Email alerts keep working whatever this does.

## Two providers, one switch

Settings -> **WhatsApp alerts** -> Provider. The choice is a setting, not a rebuild; you can change
it later without touching code or the agents.

| | Cloud API (Meta) | Self-hosted gateway |
| --- | --- | --- |
| Route | Meta's official WhatsApp Business Cloud API | A gateway on the hospital network that accepts an HTTP POST (whatsapp-web.js, Baileys, n8n, a vendor appliance) |
| Needs | Meta business account, a phone number id, an approved utility template, an access token | A server and a spare phone number |
| Cost | Per 24-hour conversation, charged by Meta | None per message |
| Message shape | A template with three body parameters | Plain text, whatever you write |
| Risk | Meta can reject the template or the number | **Unofficial connection: WhatsApp can ban the number without warning, and a ban is immediate** |

Both are OFF until someone turns one on. If the gateway is chosen, use a spare number, never the
hospital's main line.

## What is sent

Both providers receive the same three facts: what happened, which server, and the console link.

**Cloud API** - a template, because WhatsApp only allows free-form text inside a 24-hour customer
window. Create a Utility template in the Meta dashboard with three body parameters, for example:

```
FileGuard: {{1}}
Server: {{2}}
{{3}}
```

Arabic version, same three parameters:

```
تنبيه FileGuard: {{1}}
السيرفر: {{2}}
{{3}}
```

Then fill in the template name (`fileguard_alert` by default), its language code (`ar`, `en_US`, ...)
and the phone number id. The API version defaults to `v21.0`; Meta retires old versions, so check it
when you set this up.

**Gateway** - one JSON POST per number:

```
POST <gateway address>
Authorization: Bearer <token, if set>
Content-Type: application/json

{"to": "201234567890", "message": "FileGuard: Burst of file activity on HOSP-FILESRV01\nServer: HOSP-FILESRV01\n412 files in 60 s by NILEHOPE\\ahmed\nhttp://console:8080"}
```

The number is digits only, country code first. A gateway that needs a different field name or a
`@c.us` suffix is a two-line change in `whatsapp.py::_gateway_payload`; nothing else moves.

## Tokens

Neither token is stored in the database.

- `FC_WHATSAPP_TOKEN` - the Cloud API access token (a permanent system-user token).
- `FC_WHATSAPP_GATEWAY_TOKEN` - optional bearer token for the gateway.

Set them in the console's environment (or its service definition) and restart the console. The
Settings panel says whether each one is set.

## What it costs when it fails

A WhatsApp failure never loses an alert. The alert is recorded in the console first; the email leg and
the WhatsApp leg each report their own outcome, and the alert record says which ones worked
(`console and email; WhatsApp sent to 2`, `console and email; WhatsApp failed: HTTP 401 ...`). Every
attempt lands in `whatsapp_log` (shown in the panel, last 200 kept) and in the audit trail as
`whatsapp.settings.save`, `whatsapp.test`.

The **Send a test message** button proves the configuration before an incident does.

## Switches

| Setting | Default | What it does |
| --- | --- | --- |
| Send WhatsApp alerts | off | The master switch |
| Provider | Cloud API | Which sender is used |
| Numbers | none | Up to 10, digits with country code |
| Send burst alerts | on (inside the master) | Possible ransomware on a file server |
| Send the standalone signals | on (inside the master) | Shadow copy deletion, known ransomware extension, decoy file opened |

The automatic response (session cut, AD disable) still notifies by email; WhatsApp carries the
detection, not the response log.

## Limits, stated

- WhatsApp is not a paging system: delivery can lag, and a phone that is off is a phone that is off.
  It is a second channel beside email, not a replacement for a phone call during an incident.
- The Cloud API charges per conversation; a hospital that alerts often will see a bill.
- The gateway route is unofficial. Treat the number as disposable and the account as one that may
  disappear.
- The console needs outbound HTTPS to `graph.facebook.com` for the Cloud API, or a route to the
  gateway for the other.
