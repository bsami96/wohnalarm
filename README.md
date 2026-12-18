# stwdo.de Wohnangebote monitor

Two-script pipeline for https://www.stwdo.de/wohnen/aktuelle-wohnangebote.

## Files

| File | Role |
|------|------|
| `stwdo-wohnangebote.py` | Fetcher. Solves the mosparo spam gate with Playwright, writes `wohnangebote.html`. Exit `0` = unlocked, `2` = bypass failed. |
| `ilan_takip.py` | Parser. Reads the HTML, matches `Einzelapartment(s)` (excluding Hagen/Iserlohn), dedupes in `ilanlar.sqlite3`, sends new ones to Telegram. |
| `.github/workflows/stwdo-monitor.yml` | Runs fetcher -> parser on a schedule, caches cookie + DB, passes Telegram secrets. |

## Local use

```bash
pip install playwright && playwright install chromium

python stwdo-wohnangebote.py              # bypass -> wohnangebote.html
python ilan_takip.py wohnangebote.html    # preview matches
python ilan_takip.py wohnangebote.html --init   # record current, silent
python ilan_takip.py wohnangebote.html --send   # send new ones to Telegram
python ilan_takip.py --test               # pair + test Telegram
```

## GitHub Actions setup

1. Repo secrets: `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`.
2. Run the workflow once with **init = true** (workflow_dispatch) to record current listings silently.
3. Subsequent scheduled runs use `--send`.

## State files (cached by the workflow, not committed)

- `stwdo_state.json` - mosparo cookie / storage state
- `ilanlar.sqlite3` - seen listing IDs

## Schedule (Europe/Berlin, Mon-Fri)

- 10:00-13:00 -> every 5 min
- 13:00-18:00 -> every 20 min

## Verify the card link format

The parser expects links like `/freie-zimmer/<id>/`. After a fetch, confirm:

```bash
grep -o 'href="[^"]*"' wohnangebote.html | sort -u | head -50
```

If the links differ, adjust the regex in `ilan_takip.py` -> `Cards.handle_starttag`.
