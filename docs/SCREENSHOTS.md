# Screenshots

The images in the README and in [GUI.md](GUI.md) come from the app's **offline
sample run**, so they never contain real business or contact data.

| File | Shows |
|---|---|
| `img/gui-form.png` | The search form: kind of lead, area, business-type chips, data sources |
| `img/gui-results.png` | A finished run: counts, downloads, sortable table with email checks (light) |
| `img/gui-results-dark.png` | The same, in dark mode |

## Regenerating them

```bash
leadgen-gui --serve --port 5057 --data-dir /tmp/leadgen-shots &
npm install playwright && npx playwright install chromium      # once
node scripts/capture_screenshots.js
```

Then compress the PNGs (they are committed). Always capture from the offline sample,
never from a real search: see [Responsible use](RESPONSIBLE_USE.md).
