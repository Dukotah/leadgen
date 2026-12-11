"""
CLI for the universal lead engine.

    python -m leadgen --list
    python -m leadgen --vertical web_design --market austin_tx --out austin_web
    python -m leadgen --vertical web_design --market "Boulder, Colorado" --sources overture osm
    python -m leadgen --vertical web_design --market phoenix_az --no-enrich --limit 200
"""

from __future__ import annotations

import argparse
import sys

from . import all_verticals, get_vertical, run_pipeline
from .console import enable_utf8
from .pipeline import last_outputs


def main(argv=None) -> int:
    args_list = list(sys.argv[1:] if argv is None else argv)
    if args_list and args_list[0] == "gui":
        # `leadgen gui [--browser|--serve|--port N|--data-dir DIR]`
        from .gui.launch import main as gui_main

        return gui_main(args_list[1:])
    if args_list and args_list[0] == "dnc":
        return _dnc_main(args_list[1:])
    if args_list and args_list[0] == "mcp":
        # `leadgen mcp [--data-dir DIR]`: serve the agent tools over MCP (stdio)
        from .mcp_server import main as mcp_main

        return mcp_main(args_list[1:])
    # Make logging robust on Windows consoles / redirected output, where the
    # default code page (cp1252) can't encode the glyphs in our progress lines.
    enable_utf8()

    ap = argparse.ArgumentParser(prog="leadgen", description="Universal lead-gen engine")
    ap.add_argument("--list", action="store_true", help="list available verticals and exit")
    ap.add_argument(
        "--demo",
        action="store_true",
        help="run the full pipeline on bundled sample businesses, fully offline (no --market needed)",
    )
    ap.add_argument(
        "--list-markets", action="store_true", help="list the saved named markets and exit"
    )
    ap.add_argument("--vertical", help="vertical key (see --list)")
    ap.add_argument("--market", help="named market key or a geocodable place name")
    ap.add_argument(
        "--sources",
        nargs="+",
        default=None,
        choices=[
            "overture",
            "osm",
            "socrata",
            "npi",
            "foursquare",
            "arcgis",
            "wikidata",
            "ckan",
            "localfile",
            "url_csv",
        ],
        help="data sources: overture/osm (maps), socrata/arcgis/ckan "
        "(open-data), npi (healthcare), wikidata, foursquare "
        "(deep/slow), localfile/url_csv (your own CSV/XLSX)",
    )
    ap.add_argument("--limit", type=int, help="cap businesses collected")
    ap.add_argument(
        "--enrich-cap",
        type=int,
        default=150,
        help="enrich only the top-N businesses (cost control)",
    )
    ap.add_argument("--no-enrich", action="store_true", help="skip per-site enrichment")
    ap.add_argument("--out", help="output filename stem (writes <stem>_crm.csv + <stem>.xlsx)")
    ap.add_argument(
        "--category",
        "-c",
        nargs="+",
        default=None,
        metavar="TYPE",
        help='business type(s) to look for, e.g. --category plumber electrician "hair salon". '
        "Narrows every source to those types (synonyms and plurals are understood). "
        "Default: whatever the vertical targets.",
    )
    ap.add_argument(
        "--no-qualify",
        action="store_true",
        help="keep every lead (skip the qualify gate that drops businesses with no "
        "obvious web problem)",
    )
    ap.add_argument(
        "--strict",
        action="store_true",
        help="aggressive net: keep only undeniable (or render-confirmed) problems; "
        "drop unproven suspects",
    )
    ap.add_argument(
        "--no-verify-emails",
        action="store_true",
        help="skip the email gate (blocked TLDs, wrong-organization rule, MX lookup)",
    )
    ap.add_argument(
        "--smtp-probe",
        action="store_true",
        help="also RCPT-probe custom-domain emails over SMTP (needs outbound port 25 "
        "and LEADGEN_SMTP_HELO / LEADGEN_SMTP_FROM)",
    )
    ap.add_argument("--config", help="path to a leadgen.toml (default: auto-find in cwd)")
    ap.add_argument(
        "--format",
        nargs="+",
        default=None,
        choices=["jsonl", "json", "vcard", "per-tier", "report"],
        help="extra output formats to write alongside the CSV/XLSX",
    )
    ap.add_argument("--localfile", help="path to your own CSV/XLSX (with --sources localfile)")
    ap.add_argument("--url-csv", help="URL of a public CSV (with --sources url_csv)")
    ap.add_argument(
        "--count",
        "--dry-run",
        dest="count",
        action="store_true",
        help="collect + dedupe only; print per-source counts and total, "
        "then exit without enriching/scoring/exporting",
    )
    ap.add_argument("--quiet", action="store_true", help="suppress the per-step progress log")
    ap.add_argument(
        "--verbose",
        action="store_true",
        help="print all progress detail (default is already verbose)",
    )
    ap.add_argument("--log-file", help="also tee progress lines to this file")
    ap.add_argument(
        "--weight",
        action="append",
        default=None,
        metavar="KEY=VALUE",
        help="set a tunable weight (repeatable), passed to the vertical "
        "via config_override['weights']",
    )
    ap.add_argument(
        "--deep-contacts",
        action="store_true",
        help="also fetch up to 4 contact/about/team pages per business that lacks an "
        "email or an owner (slower, much better contacts)",
    )
    ap.add_argument(
        "--no-mail-security",
        action="store_true",
        help="skip the SPF/DMARC posture check of each website domain (two DNS lookups)",
    )
    ap.add_argument(
        "--exclude-seen",
        action="store_true",
        help="drop businesses exported by any earlier run (uses the ledger in your Lead "
        "Engine folder) and record this run's results there",
    )
    ap.add_argument(
        "--dnc",
        metavar="FILE.csv",
        help="block every email/phone/name in this CSV, permanently (do-not-contact), then run",
    )
    ap.add_argument(
        "--print-json",
        action="store_true",
        help="print the leads to stdout as a JSON array (display columns only) and send "
        "the progress log to stderr, for scripts and agents",
    )
    ap.add_argument(
        "--json-summary",
        action="store_true",
        help="after the run, print a one-line JSON summary to stdout",
    )
    args = ap.parse_args(argv)

    if args.list:
        for k, v in sorted(all_verticals().items()):
            print(f"  {k:18s} {v.label}")
        return 0

    if args.list_markets:
        from .geo import MARKETS

        for k in sorted(MARKETS):
            s, w, n, e = MARKETS[k]
            print(f"  {k:22s} bbox=({s}, {w}, {n}, {e})")
        return 0

    # Config file: CLI flags win; the file fills the gaps.
    from .config import find_config, load_config

    cfg_path = args.config or find_config()
    file_cfg = load_config(cfg_path) if cfg_path else {}

    vertical_key = (
        args.vertical or file_cfg.get("default_vertical") or ("web_design" if args.demo else None)
    )
    market = args.market or file_cfg.get("default_market") or ("(demo)" if args.demo else None)
    if not vertical_key or not market:
        ap.error(
            "--vertical and --market are required (via flags, a leadgen.toml, --demo, or --list)"
        )

    categories = args.category or file_cfg.get("categories") or None
    sources = tuple(args.sources or file_cfg.get("sources") or ["overture"])
    limit = args.limit if args.limit is not None else file_cfg.get("limit")
    enrich = (not args.no_enrich) if args.no_enrich else file_cfg.get("enrich", True)
    enrich_cap = args.enrich_cap if args.enrich_cap != 150 else file_cfg.get("enrich_cap", 150)

    # Per-vertical config (socrata_datasets / arcgis_layers / npi_taxonomies / ...).
    override = dict(file_cfg.get("config") or {})
    if args.localfile:
        override["localfile_path"] = args.localfile
    if args.url_csv:
        override["url_csv"] = args.url_csv

    # --weight KEY=VALUE (repeatable) -> config_override["weights"].
    # Values are coerced to int/float when they look numeric, else kept as str.
    if args.weight:
        weights = dict(override.get("weights") or {})
        for item in args.weight:
            if "=" not in item:
                ap.error(f"--weight expects KEY=VALUE, got {item!r}")
            k, _, v = item.partition("=")
            k = k.strip()
            v = v.strip()
            try:
                weights[k] = int(v)
            except ValueError:
                try:
                    weights[k] = float(v)
                except ValueError:
                    weights[k] = v
        override["weights"] = weights

    try:
        vertical = get_vertical(vertical_key)
    except KeyError as e:
        print(e, file=sys.stderr)
        return 2

    from .logsetup import make_logger

    log = make_logger(
        quiet=args.quiet, verbose=args.verbose, log_file=args.log_file, to_stderr=args.print_json
    )

    # The contact ledger lives with the desktop app's data; the CLI touches it only
    # when asked (--exclude-seen / --dnc), so a plain run leaves no trace there.
    exclude_fn = None
    ws = None
    if args.exclude_seen or args.dnc:
        from .ledger import BLOCK_REASONS
        from .runs import Workspace

        ws = Workspace.open()
        if args.dnc:
            n = ws.ledger.block_csv(args.dnc, reason="do_not_call")
            log(f"Added {n} do-not-contact entries to {ws.ledger.path}")

        def exclude_fn(rec: dict) -> str | None:
            reasons = ws.ledger.reasons_for(rec)
            if set(reasons) & BLOCK_REASONS:
                return "blocked (do not contact)"
            if args.exclude_seen and "seen" in reasons:
                return "seen in a past run"
            return None

    # --count / --dry-run: collect + dedupe only. We disable enrichment and pass
    # no out_stem so nothing is written; run_pipeline still scores, but the cost
    # we care about (per-site enrichment + export) is skipped. We then report a
    # per-source breakdown computed from the returned leads' 'source' field.
    if args.count:
        leads = run_pipeline(
            vertical,
            market,
            sources=sources,
            limit=limit,
            enrich=False,
            enrich_cap=enrich_cap,
            demo=args.demo,
            categories=categories,
            qualify=False,  # --count is a raw collection tally; don't gate it
            verify_emails=False,
            out_stem=None,
            config_override=override or None,
            log=log,
        )
        by_source: dict[str, int] = {}
        for r in leads:
            src = r.get("source") or "unknown"
            by_source[src] = by_source.get(src, 0) + 1
        print("Per-source counts:")
        for src in sorted(by_source):
            print(f"  {src:12s} {by_source[src]}")
        print(f"  {'TOTAL':12s} {len(leads)}")
        if args.json_summary:
            import json

            print(
                json.dumps(
                    {
                        "vertical": vertical_key,
                        "market": market,
                        "sources": list(sources),
                        "total": len(leads),
                        "by_source": by_source,
                    },
                    separators=(",", ":"),
                )
            )
        return 0

    leads = run_pipeline(
        vertical,
        market,
        sources=sources,
        limit=limit,
        enrich=enrich,
        enrich_cap=enrich_cap,
        demo=args.demo,
        categories=categories,
        qualify=not args.no_qualify,
        qualify_strict=args.strict,
        deep_contacts=args.deep_contacts,
        mail_security=not args.no_mail_security,
        exclude_fn=exclude_fn,
        verify_emails=not args.no_verify_emails,
        smtp_probe=args.smtp_probe,
        out_stem=args.out or f"{vertical_key}_{market}",
        config_override=override or None,
        log=log,
    )

    # Extra output formats, written next to the CSV/XLSX stem.
    outs = last_outputs()
    if args.format and outs:
        import os

        from . import exporters

        stem = os.path.splitext(outs[0])[0]
        if stem.endswith("_crm"):
            stem = stem[:-4]
        cols = vertical.columns
        if "jsonl" in args.format:
            print("  ->", exporters.write_jsonl(leads, cols, stem + ".jsonl"))
        if "json" in args.format:
            print("  ->", exporters.write_json(leads, cols, stem + ".json"))
        if "vcard" in args.format:
            print("  ->", exporters.write_vcard(leads, stem + ".vcf"))
        if "report" in args.format:
            print("  ->", exporters.write_markdown_report(leads, stem))
        if "per-tier" in args.format:
            for t, p in exporters.write_per_tier(leads, cols, stem).items():
                print(f"  -> tier {t}: {p}")

    if ws is not None and args.exclude_seen and not args.demo:
        ws.ledger.record_seen(leads, note="cli run")

    if args.print_json:
        import json

        from .export import enriched_columns
        from .runs import project

        print(json.dumps(project(leads, enriched_columns(vertical.columns)), ensure_ascii=False))

    if args.json_summary:
        import json

        tiers = {"A": 0, "B": 0, "C": 0}
        for r in leads:
            t = r.get("tier", "C")
            tiers[t] = tiers.get(t, 0) + 1
        files = {
            "csv": outs[0] if outs else None,
            "xlsx": outs[1] if outs else None,
        }
        print(
            json.dumps(
                {
                    "vertical": vertical_key,
                    "market": market,
                    "sources": list(sources),
                    "total": len(leads),
                    "tiers": {
                        "A": tiers.get("A", 0),
                        "B": tiers.get("B", 0),
                        "C": tiers.get("C", 0),
                    },
                    "files": files,
                },
                separators=(",", ":"),
            )
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


def _dnc_main(argv: list[str]) -> int:
    """`leadgen dnc`: manage the do-not-contact ledger in your Lead Engine folder."""
    from .ledger import BLOCK_REASONS
    from .runs import Workspace

    enable_utf8()
    ap = argparse.ArgumentParser(prog="leadgen dnc", description="Do-not-contact ledger")
    sp = ap.add_subparsers(dest="cmd", required=True)
    add = sp.add_parser("add", help="block emails, phones or names")
    add.add_argument("--emails", nargs="*", default=[], help="addresses to block")
    add.add_argument("--phones", nargs="*", default=[], help="phone numbers to block")
    add.add_argument("--names", nargs="*", default=[], help="business names to block")
    add.add_argument("--csv", help="a CSV whose email/phone/name columns are all blocked")
    add.add_argument("--reason", default="blocked", choices=sorted(BLOCK_REASONS))
    sp.add_parser("stats", help="how many entries the ledger holds")
    clear = sp.add_parser("clear", help="forget entries")
    clear.add_argument("--reason", help="only entries with this reason (e.g. seen); default all")
    sp.add_parser("export", help="print the ledger as JSON")
    args = ap.parse_args(argv)
    ws = Workspace.open()
    if args.cmd == "add":
        n = ws.ledger.block(
            emails=args.emails, phones=args.phones, names=args.names, reason=args.reason
        )
        if args.csv:
            n += ws.ledger.block_csv(args.csv, reason=args.reason)
        print(f"Added {n} entries to {ws.ledger.path}")
    elif args.cmd == "stats":
        import json

        print(json.dumps({"path": ws.ledger.path, **ws.ledger.stats()}, indent=2))
    elif args.cmd == "clear":
        print(f"Removed {ws.ledger.clear(args.reason)} entries")
    elif args.cmd == "export":
        print(ws.ledger.export_json())
    return 0
