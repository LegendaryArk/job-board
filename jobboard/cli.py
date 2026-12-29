from __future__ import annotations

import argparse
import logging
import shutil
import sys
import threading
import time
from pathlib import Path

from . import config, db


def _refresh(force: bool, links: int = 0) -> int:
    from . import pipeline
    t = threading.Thread(target=pipeline.refresh, args=(force, links), daemon=True)
    t.start()
    last = ""
    while t.is_alive():
        s = pipeline.progress.state
        line = f"{s['step']} {s['done']}/{s['total']}" if s["total"] else s["step"]
        if s["step"] != last:
            print(line, flush=True); last = s["step"]
        time.sleep(0.3)
    s = pipeline.progress.state
    print(f"Finished in {s['finished'] - s['started']}s: {s['new']} new, {s['closed']} closed, {s['reopened']} reopened" + (f" (error: {s['error']})" if s["error"] else ""))
    with db.connect() as c:
        for r in c.execute("SELECT * FROM source_status ORDER BY name"):
            print(f"  {'ok ' if r['ok'] else 'FAIL'} {r['name']:<16} {r['count'] or 0:>6}  {r['message']}")
        print("Open postings:", c.execute("SELECT count(*) FROM jobs WHERE active=1").fetchone()[0])
    return 1 if s["error"] else 0


def _doctor() -> int:
    checks = [
        ("Python 3.10+", sys.version_info >= (3, 10), "install a newer Python"),
        ("Claude API key", bool(config.api_key()), "optional: add ANTHROPIC_API_KEY to .env for tailoring and cover letters"),
        ("LaTeX (latexmk)", bool(shutil.which("latexmk")), "optional: needed for resume PDFs; sudo apt install latexmk texlive-latex-extra texlive-fonts-extra"),
        ("LibreOffice", bool(shutil.which("soffice") or shutil.which("libreoffice")), "optional: needed for cover letter PDFs; sudo apt install libreoffice-writer"),
        ("Google Chrome", bool(shutil.which("google-chrome") or shutil.which("google-chrome-stable") or shutil.which("chrome")), "optional: needed for browser sites (on Mac or Windows an installed Chrome is found automatically)"),
    ]
    for name, ok, fix in checks:
        print(f"{'ok     ' if ok else 'missing'} {name}" + ("" if ok else f"  ({fix})"))
    return 0


def main() -> int:
    p = argparse.ArgumentParser(prog="jobboard")
    sub = p.add_subparsers(dest="cmd")
    s = sub.add_parser("serve", help="run the app (default)")
    s.add_argument("--no-open", action="store_true", help="don't open a browser window")
    r = sub.add_parser("refresh", help="collect postings now")
    r.add_argument("--force", action="store_true", help="poll every board, even recently checked ones")
    r.add_argument("--check-links", type=int, default=0, metavar="N", help="also open up to N older postings to see if they are gone")
    n = sub.add_parser("snapshot", help="save or load the shared data file")
    n.add_argument("action", choices=["save", "load"])
    n.add_argument("path", type=Path, help="folder to save into, or file to load")
    n.add_argument("--min-share", type=float, default=0.0, help="refuse to save if open postings fell below this share of the last run")
    k = sub.add_parser("sources", help="test every source and search for new ones")
    k.add_argument("--write", action="store_true", help="save the changes to config/sources.yaml")
    sub.add_parser("browser", help="check watchlist sites that need a real Chrome window")
    sub.add_parser("doctor", help="check optional tools")
    a = p.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    db.init()
    if a.cmd == "refresh":
        return _refresh(a.force, a.check_links)
    if a.cmd == "sources":
        from . import sourcecheck
        print(sourcecheck.run(a.write))
        return 0
    if a.cmd == "snapshot":
        from . import snapshot
        if a.action == "save":
            print(snapshot.write(a.path, a.min_share))
        else:
            s = snapshot.apply(snapshot.unpack(a.path.read_bytes()))
            print(f"Loaded {s.new} new postings")
        return 0
    if a.cmd == "doctor":
        return _doctor()
    if a.cmd == "browser":
        from . import browser
        for r in browser.run():
            print(f"  {r['status']:<8} {r['company']:<18} {r['count']:>4}  {r['message']}")
        return 0
    import uvicorn
    if not getattr(a, "no_open", False):
        import webbrowser
        threading.Timer(1.2, webbrowser.open, (f"http://127.0.0.1:{config.PORT}",)).start()
    print(f"Job board: http://127.0.0.1:{config.PORT}  (Ctrl+C to stop)")
    uvicorn.run("jobboard.app:app", host="127.0.0.1", port=config.PORT, log_level="warning")
    return 0


if __name__ == "__main__":
    sys.exit(main())
