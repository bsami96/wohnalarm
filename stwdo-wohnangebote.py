#!/usr/bin/env python3
"""
stwdo.de Wohnangebote - mosparo bypass + HTML fetcher.

Fetches https://www.stwdo.de/wohnen/aktuelle-wohnangebote and solves the
mosparo spam gate WITHOUT a human click. Writes the unlocked page to
<out>.html so a separate parser (ilan_takip.py) can read the listings.

Exit codes:
    0  unlocked, HTML written
    2  mosparo bypass failed (HTML may still be the gated page)

Anti-spam hygiene (keeps mosparo difficulty low)
------------------------------------------------
- One page load per check, no reload loops
- Persists cookies across runs (stwdo_state.json) so most runs skip the PoW
- Realistic UA, de-DE locale, normal viewport
- Small random jitter before loading so checks never look like a metronome

Run
---
    pip install playwright && playwright install chromium
    python stwdo-wohnangebote.py              # headless (GitHub Actions)
    python stwdo-wohnangebote.py --headed     # watch it work
"""

from __future__ import annotations

import argparse
import random
import time
from pathlib import Path

from playwright.sync_api import TimeoutError as PWTimeoutError
from playwright.sync_api import sync_playwright

TARGET = "https://www.stwdo.de/wohnen/aktuelle-wohnangebote"
GATE_FORM = "#housing-offers-access-form"
STATE_FILE = Path("stwdo_state.json")
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def log(msg: str) -> None:
    print(msg, flush=True)


# --------------------------------------------------------------------------- #
# mosparo bypass
# --------------------------------------------------------------------------- #

def _click_mosparo(page, verbose: bool) -> bool:
    """Click the mosparo checkbox/box. Returns True if something was clicked."""
    # The visible thing a human clicks is the .mosparo-box container / the
    # .mosparo-checkbox label. The real <input> is often visually hidden, so we
    # click the container and fall back to a JS click on the input.
    selectors = [
        ".mosparo-box .mosparo-checkbox",
        ".mosparo-checkbox",
        ".mosparo-box",
        "[class*='mosparo'][class*='checkbox']",
        ".mosparo-box input[type=checkbox]",
        ".mosparo-box button",
    ]
    for sel in selectors:
        loc = page.locator(sel).first
        try:
            if loc.count() == 0:
                continue
            loc.click(timeout=4000, force=True)
            if verbose:
                log(f"    [click] {sel}")
            return True
        except Exception:
            continue

    # Last resort: JS click on whatever mosparo checkbox input exists.
    try:
        clicked = page.evaluate(
            """() => {
                const el = document.querySelector(
                    '.mosparo-box input[type=checkbox], .mosparo-checkbox input, .mosparo-checkbox'
                );
                if (el) { el.click(); return true; }
                return false;
            }"""
        )
        if clicked:
            if verbose:
                log("    [click] JS fallback")
            return True
    except Exception:
        pass
    return False


def bypass_mosparo(page, verbose: bool = False) -> bool:
    """Load the page and, if gated, solve mosparo. Returns True if unlocked."""
    page.goto(TARGET, wait_until="domcontentloaded")
    page.wait_for_timeout(1500)

    if page.locator(GATE_FORM).count() == 0:
        log("[+] Gate not present - page already unlocked (cookie valid).")
        return True

    log("[*] Gate detected - solving mosparo automatically ...")
    t0 = time.time()

    # Wait for the mosparo widget to render.
    try:
        page.wait_for_selector(
            ".mosparo-box, .mosparo-checkbox, input[name^='mosparo__']",
            timeout=20_000,
        )
    except PWTimeoutError:
        log("[!] mosparo widget never rendered.")
        return False

    # Click the box to kick off the PoW grind.
    clicked = _click_mosparo(page, verbose)
    if verbose:
        log(f"    checkbox clicked: {clicked}")

    # Wait for the auto-submit navigation (mosparo calls form.requestSubmit()
    # once the PoW check passes).
    try:
        with page.expect_navigation(wait_until="load", timeout=150_000):
            pass
    except PWTimeoutError:
        if page.locator(GATE_FORM).count() == 0:
            log(f"[+] Unlocked in {time.time() - t0:.1f}s (no nav wait needed).")
            return True
        log(f"[!] No unlock navigation after {time.time() - t0:.0f}s.")
        return False

    try:
        page.wait_for_load_state("networkidle", timeout=15_000)
    except PWTimeoutError:
        pass

    if page.locator(GATE_FORM).count() > 0:
        log(f"[!] Gate still present after {time.time() - t0:.0f}s - bypass failed.")
        return False

    log(f"[+] Unlocked in {time.time() - t0:.1f}s.")
    return True


def main() -> int:
    ap = argparse.ArgumentParser(description="stwdo.de mosparo bypass + HTML fetcher")
    ap.add_argument("--headed", action="store_true", help="show the browser")
    ap.add_argument("--out", default="wohnangebote", help="output basename")
    args = ap.parse_args()

    # Small random jitter so checks are not perfectly periodic.
    time.sleep(random.uniform(0, 8))

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=not args.headed,
            args=[
                "--disable-blink-features=AutomationControlled",
                "--no-sandbox",
            ],
        )

        ctx_kwargs = {
            "locale": "de-DE",
            "user_agent": UA,
            "viewport": {"width": 1366, "height": 900},
        }
        if STATE_FILE.exists():
            ctx_kwargs["storage_state"] = str(STATE_FILE)

        context = browser.new_context(**ctx_kwargs)
        page = context.new_page()

        if args.headed:
            page.on(
                "request",
                lambda r: log(f"    -> {r.method} {r.url}")
                if "mosparo" in r.url
                else None,
            )

        unlocked = bypass_mosparo(page, verbose=args.headed)

        html = page.content()
        Path(args.out + ".html").write_text(html, encoding="utf-8")
        context.storage_state(path=str(STATE_FILE))
        browser.close()

    if not unlocked:
        log("FETCH: BYPASS_FAILED")
        return 2

    log(f"FETCH: OK -> {args.out}.html")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
