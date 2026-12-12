# The Lead Engine app, step by step

Lead Engine is a small program that runs on your own computer. You open it, tell it
what kind of business to look for and where, and it hands back a spreadsheet of
scored leads. This page covers every control, where your files go, and what to do
when something looks wrong.

## Opening it

| How you installed it | How to open it |
|---|---|
| Downloaded the app | Double-click `LeadEngine-windows.exe` / `LeadEngine-macos` / `LeadEngine-linux` |
| `pipx install "leadgen[gui] @ git+https://github.com/Dukotah/leadgen"` | Run `leadgen-gui` (or `leadgen gui`) |
| From a clone | `python -m leadgen.gui`, or `gui/run.sh` / `gui\run.bat` |
| Docker | `docker run --rm -p 5000:5000 -v "$PWD/lead-engine:/data" leadgen`, then open http://localhost:5000 |

Options (for `leadgen-gui`, and for the downloaded app when started from a terminal):

| Option | What it does |
|---|---|
| `--browser` | Use your web browser instead of an app window |
| `--serve` | Headless: just serve the page and print the address (servers, Docker) |
| `--port 8080` | Use a particular port (a stable port keeps your saved settings) |
| `--data-dir ~/leads` | Keep exports and history somewhere else |
| `--host 0.0.0.0` | Listen on every network interface (see *Security* first) |
| `--version` | Print the version |

## The form

1. **What should we look for?** The kind of lead. "Local businesses that need a
   website" is the default and the most general. Others look for businesses with no
   online booking, no menu link, a missing SSL certificate, and so on. The grey line
   under the box explains the one you chose.
2. **Area.** Any city, county or metro ("Austin, Texas"). It is looked up with
   OpenStreetMap's free geocoder. A few saved areas are in the dropdown, and the
   places you search are remembered.
3. **Type of business** *(optional)*. Click chips or type your own, separated by
   commas: `plumber, hair salon`. Plurals and close synonyms are understood (typing
   "plumbers" also finds "plumbing"). Matching is whole-word, so "bar" does not find
   barbers. Leave it empty to see every kind of business.
4. **Where the data comes from.** The defaults are right for most searches.
   *Nationwide business directory* (Overture Maps) and *Live map data* (OpenStreetMap)
   are the broad ones. *New-business records* are just-licensed businesses from city
   open-data portals (coverage varies by city). *Healthcare providers* is the US
   federal provider registry. *Foursquare* is a deep scan that takes a couple of
   minutes. If a search comes back empty, tick another source.
5. **Skip people already in your CRM** *(optional)*. Upload your current contact list
   as a CSV. Businesses whose name matches one in the list are removed, so you never
   get a duplicate.
6. **Or check a list you already have** *(optional)*. Upload a CSV of businesses
   (from a conference, a Google Maps export, a purchased list). Recognised columns
   include name, website, phone, email, city, state, zip and category, with or
   without capital letters and spaces ("Business Name", "E-mail"). There is no area
   search: the list is audited, its emails are checked, and it is scored.

### Advanced options

- **Visit each website for deeper detail.** On by default. It is what finds owners,
  socials, hours and website problems.
- **Deep-check at most this many.** Caps how many websites are visited (default 150).
  Raise it for a thorough run; set it to 0 to skip site visits entirely.
- **Stop after this many found.** A safety limit for very large areas.
- **How picky should we be?** *Balanced* (default) keeps clear problems and likely
  ones; *Strict* keeps only problems it can prove from a quick look; *Keep everything*
  turns the filter off.
- **Check that emails can receive mail.** On by default; see below.
- **Look harder for a person and an email.** Reads up to four contact / about /
  team pages for each business that lacks an email or an owner. Slower, and finds
  many more of both. The page each was found on is in the downloads.
- **Skip businesses from my past runs.** Uses the ledger in your Lead Engine folder
  (`ledger.sqlite`). Contacts you have blocked are always skipped, whatever this
  box says; block them from the command line with `leadgen dnc add --emails …`
  or `leadgen dnc add --csv unsubscribes.csv`.

### Settings

*Settings & defaults* stores your preferred data sources, the deep-check cap and an
optional **contact** (an email address or website). The contact is added to the
browser identity sent when visiting a business's website, so an owner who spots
the request in their logs can see who sent it and reach you. It is stored on your
computer only.

## Reading the results

- **Tier.** 🟢 *Call first* are clear problems (no website, only a social page, a
  dead or insecure site). 🟡 *Worth a call* are likely problems that a quick look in
  a browser should confirm. 🔴 *Lower priority* are weak fits.
- **Email evidence.** *on their site* means the business publishes that exact address on its own website today, the strongest free sign it is alive. *domain only* means the site shows a different mailbox on that domain. *site dead* means the site is gone, which is also how dead mailboxes look.
- **Email security** (in the column picker). Whether the website domain publishes SPF and DMARC, read from DNS. *no SPF* / *no DMARC* means anyone could send mail as that business; an honest opener for IT services.
- **Email check.** *email removed* means the address would bounce or belongs to another company (hover for the reason; it is kept in the downloads' `email_rejected` column). *verified* means the address was positively confirmed; *domain ok*
  means the domain can receive mail but the mailbox was not tested; *risky* means the
  domain accepts anything or is a free provider with many dead inboxes; *not checked*
  means the check was off or you ran the offline sample. Addresses that would bounce
  or belong to a different company are **removed** from the email column and kept in
  the downloads' `email_rejected` column.
- **The table.** Click a heading to sort, use the filter box, and open **Columns** to
  show more (owner, socials, hours, accessibility notes and more). Phone numbers and
  emails have a *copy* button and are clickable; websites open in your browser.
  The ✓ and ✕ buttons mark a lead *contacted* or *not interested*; the marks are kept
  between runs.
- **Export filtered view** saves exactly what the table currently shows.

## Downloads and your files

Every run is saved automatically. The downloads are:

| File | For |
|---|---|
| Spreadsheet (`.xlsx`) | Reading and calling from. Color-coded by tier |
| For your CRM (`.csv`) | Importing. Every column, stable headers; see [CRM_HANDOFF.md](CRM_HANDOFF.md) |
| JSON | Scripts and other tools |
| Contacts (`.vcf`) | Importing names and numbers into a phone or address book |

They are written to a normal folder, so you can find them without the app:

| System | Folder |
|---|---|
| Windows / macOS / Linux | `Documents/Lead Engine/exports` (or `~/Lead Engine/exports` if there is no Documents folder) |
| Docker | `/data/exports` (the folder you mounted) |

The **Open folder** button opens it. Set `LEADGEN_DATA_DIR` (or `--data-dir`) to keep
everything somewhere else. The same folder holds `history.sqlite` (what **Past runs**
reads) and `lead-engine.log`. The 50 most recent runs are kept; older ones and their
files are removed automatically. Deleting a run in the app deletes its files too.

## Troubleshooting

**A search came back empty.** Try ticking another data source, loosening the
business type, or choosing *Keep everything* under *How picky should we be?* Small
towns have thin open data. The app also says in plain words which source returned
nothing.

**"A data source failed" with a Retry button.** Public servers (especially the
OpenStreetMap Overpass mirrors) are sometimes busy. Wait a minute and retry. **Check
my connection** tests each source separately and says which is down.

**The window does not open / is blank.** Run `leadgen-gui --browser` to use your
normal browser. On Linux the native window needs GTK or Qt bindings; the app falls
back to the browser on its own when they are missing.

**Windows or macOS warns about an unknown app.** The downloads are not code-signed
yet. Choose *More info → Run anyway* (Windows) or right-click → *Open* (macOS), and
verify the file first (see the README).

**The page says the port is busy.** Another program holds port 5000. The app picks
the next free port automatically; use `--port` to choose one.

**Docker: "permission denied" on the mounted folder.** The container runs as user
10001. Make the folder writable by that user, or run with `--user "$(id -u)"`.

**A run seems stuck.** Press **Stop**. It halts at the next safe point (between
sources and stages); a request already in flight finishes first. Nothing is saved
for a stopped run.

## Privacy and security

- Everything runs on your computer. The only network traffic is to the public data
  sources you select, DNS lookups for the email check, and one visit to each
  business's own homepage.
- Lead Engine listens only on your own machine (`127.0.0.1`). It refuses requests
  whose `Host` header is not a loopback name (blocking DNS-rebinding attacks), refuses
  state-changing requests that do not come from its own page (blocking other web
  pages from starting runs), and sends no cross-site headers. Only public web
  addresses are ever fetched, including across redirects.
- If you must reach it from another machine (a home server), put it behind a VPN or an
  authenticating proxy, and add the name you use to `LEADGEN_ALLOWED_HOSTS`
  (comma-separated). There is no login of its own, so do not expose it to the internet.
- Reporting a vulnerability: see [SECURITY.md](https://github.com/Dukotah/leadgen/blob/main/SECURITY.md).
