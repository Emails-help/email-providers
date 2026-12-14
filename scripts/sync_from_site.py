#!/usr/bin/env python3
"""Bring providers/ and dist/ in line with the live dataset on emails.help.

The website is where providers are checked and edited; this repository is the
copy people diff, cite and send pull requests to. This script copies the site's
answer in, one file per provider, and keeps the repository's structured
`auth_methods` for any provider the site does not yet publish it for.

    python3 scripts/sync_from_site.py                       # from https://emails.help
    python3 scripts/sync_from_site.py --source dataset.json # from a saved copy

It never invents a value. A provider new to the repository gets
`auth_methods: null` ("the provider does not say") until it is curated, and the
same rules the validator enforces are applied before anything is written.
Run scripts/validate.py and scripts/build_autoconfig.py afterwards.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
ENDPOINT = "https://emails.help/api/email-providers.json"
METHODS = {"password", "app-password", "oauth2"}


def load_site(source: str | None) -> dict:
    if source:
        return json.loads(pathlib.Path(source).read_text(encoding="utf-8"))
    request = urllib.request.Request(
        ENDPOINT,
        headers={"Accept": "application/json", "User-Agent": "Emails-help/email-providers sync"},
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.loads(response.read().decode("utf-8"))


def existing_auth_methods() -> dict[str, list[str] | None]:
    known: dict[str, list[str] | None] = {}
    for path in sorted((ROOT / "providers").glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            continue
        if isinstance(data, dict) and "slug" in data:
            known[data["slug"]] = data.get("auth_methods")
    return known


def publishable_methods(provider: dict, methods) -> list[str] | None:
    """Apply the validator's rules so a synced file can never fail them."""
    if provider.get("client_access") is False:
        return None
    if not isinstance(provider.get("authentication"), str) or not provider["authentication"].strip():
        return None
    if not provider.get("sources"):
        return None
    if not isinstance(methods, list):
        return None
    cleaned = []
    for method in methods:
        if method in METHODS and method not in cleaned:
            cleaned.append(method)
    return cleaned or None


def merged(provider: dict, known: dict) -> dict:
    """The site's row, with auth_methods carried over when the site lacks it."""
    if "auth_methods" in provider:
        methods = provider["auth_methods"]
    else:
        methods = known.get(provider.get("slug"))

    out: dict = {}
    for key, value in provider.items():
        if key == "auth_methods":
            continue
        out[key] = value
        if key == ("authentication" if provider.get("client_access", True) else "client_access"):
            out["auth_methods"] = None
    out["auth_methods"] = publishable_methods(provider, methods)
    return out


def dump(data) -> str:
    # Same shape as the site's PHP export: four-space indent, unescaped
    # slashes and Unicode, trailing newline.
    return json.dumps(data, indent=4, ensure_ascii=False) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--source", help="Read the dataset from this file instead of emails.help")
    args = parser.parse_args()

    site = load_site(args.source)
    providers = site.get("providers")
    if not isinstance(providers, list) or not providers or not isinstance(site.get("version"), int):
        print("The site did not return a recognisable dataset; nothing written.")
        return 1

    known = existing_auth_methods()
    rows = [merged(p, known) for p in providers if isinstance(p, dict) and p.get("slug")]
    slugs = {row["slug"] for row in rows}

    folder = ROOT / "providers"
    added, changed, removed = [], [], []
    for row in rows:
        path = folder / f"{row['slug']}.json"
        text = dump(row)
        if not path.exists():
            added.append(row["slug"])
        elif json.loads(path.read_text(encoding="utf-8")) != row:
            changed.append(row["slug"])
        path.write_text(text, encoding="utf-8")
    for path in sorted(folder.glob("*.json")):
        if path.stem not in slugs:
            removed.append(path.stem)
            path.unlink()

    combined = {key: value for key, value in site.items() if key != "providers"}
    combined["count"] = len(rows)
    combined["providers"] = rows
    dist = ROOT / "dist" / "email-providers.json"
    if dist.exists() and not (added or changed or removed):
        # The site stamps a fresh "generated" time on every request. When no
        # provider changed, keep the old stamp so the weekly run opens no PR.
        previous = json.loads(dist.read_text(encoding="utf-8"))
        if previous.get("providers") == rows:
            for key in ("generated", "generated_at"):
                if key in previous and key in combined:
                    combined[key] = previous[key]
    dist.write_text(dump(combined), encoding="utf-8")

    print(f"{len(rows)} providers: {len(added)} added, {len(changed)} changed, {len(removed)} removed.")
    for label, items in (("added", added), ("changed", changed), ("removed", removed)):
        if items:
            print(f"  {label}: {', '.join(items)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
