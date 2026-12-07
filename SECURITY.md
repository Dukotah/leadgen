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

The optional GUI/desktop app serves a local web UI bound to `127.0.0.1` for your
own use, with these protections (reports of ways around any of them are in scope):

- **DNS rebinding.** Requests whose `Host` header is not a loopback name are refused
  (extra names must be listed in `LEADGEN_ALLOWED_HOSTS`), so a hostile hostname
  pointing at your machine cannot read your results.
- **Cross-site request forgery.** Every state-changing request must carry a custom
  header only the app's own page sends, and requests whose `Origin` or
  `Sec-Fetch-Site` say they are cross-site are refused, so another web page cannot
  start a run or delete your history.
- **Outbound requests.** Only public web addresses are fetched (private, loopback,
  link-local and internal names are blocked, redirects are followed one hop at a
  time and each hop is checked), so a crafted dataset record cannot aim the tool at
  your router or a cloud metadata service.
- **Files.** Downloads are served only from the exports folder; names come from the
  app's own database and are re-checked against that folder.
- **Browser hardening.** A Content-Security-Policy, `X-Frame-Options: DENY`,
  `nosniff` and `no-referrer` are sent on every response.

There is no login, so don't expose the app to untrusted networks.

Because it processes data fetched from third-party sources, the security surface
is mostly **parsing untrusted input** (HTML, JSON, CSV, geo data). Reports about
crashes, resource exhaustion, or injection from crafted source data are in scope
and welcome.
