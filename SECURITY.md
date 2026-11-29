# Security Policy

## Reporting a vulnerability

Please report security issues **privately** — do not open a public issue for
anything that could put users at risk.

- Use GitHub's **[Report a vulnerability](../../security/advisories/new)** form
  (Security → Advisories). It opens a private advisory only the maintainer can see.

Include enough to reproduce: affected version/commit, steps, and the impact you
observed. We'll acknowledge your report, investigate, and keep you posted on a fix.
Please give us reasonable time to ship a fix before any public disclosure.

## Supported versions

Security fixes land on `main` and ship in the next release; older tags are not
back-patched. Release binaries carry SHA-256 checksums and a GitHub build
provenance attestation (see the README's *Verify a download* section).

| Version | Supported |
|---|---|
| latest release / `main` | ✅ |
| older releases | ❌ |

## Threat model (what this tool is)

leadgen is a **local** tool. It runs on your machine, takes no inbound
connections, and stores no credentials — it is **key-free** by design. Its only
network activity is **outbound requests** to open public data sources (Overture,
OpenStreetMap/Overpass, Socrata, NPI, ArcGIS, the Foursquare open mirror) and a
single polite fetch of each prospect's own homepage during the website audit
(robots.txt honoured, one request per second per host, identify yourself via the
`LEADGEN_UA` environment variable), DNS MX lookups for the email gate, and, only
when you opt in with `--smtp-probe` and your own `LEADGEN_SMTP_HELO` /
`LEADGEN_SMTP_FROM`, one SMTP `RCPT TO` conversation per custom-domain address.
It does not query search engines.

The optional GUI/desktop app serves a local web UI bound to localhost for your own
use; don't expose it to untrusted networks.

Because it processes data fetched from third-party sources, the security surface
is mostly **parsing untrusted input** (HTML, JSON, CSV, geo data). Reports about
crashes, resource exhaustion, or injection from crafted source data are in scope
and welcome.
