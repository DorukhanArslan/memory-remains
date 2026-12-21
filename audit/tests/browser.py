"""Optional Chromium smoke test for the generated self-contained dashboard."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def exercise(folder: Path, destination: Path, browser: str | None) -> dict:
    from playwright.sync_api import sync_playwright

    report = json.loads((folder / "report.json").read_bytes())
    destination.mkdir(parents=True, exist_ok=False)
    errors = []
    attempts = {}
    with sync_playwright() as playwright:
        runtime = playwright.chromium.launch(executable_path=browser, headless=True)
        page = runtime.new_page(viewport={"width": 1420, "height": 920})
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("request", lambda request: errors.append("Unexpected request " + request.url))
        page.set_content((folder / "dashboard.html").read_text(encoding="utf-8"), timeout=120000)
        page.set_default_timeout(6000)
        if report["refs"]["upstream"]["commit"][:10] not in page.locator("#refs").inner_text():
            raise AssertionError("Wrong reference")
        page.screenshot(path=destination / "desktop.png")
        for name in page.locator("#views button").all_text_contents():
            page.locator("#views").get_by_text(name, exact=True).click()
            attempts[name] = page.locator("#total").inner_text()
            page.locator("#columns button").first.click()
            if page.locator("#body button").count():
                page.locator("#body button").first.click()
                if not page.locator("#detail").is_visible():
                    raise AssertionError("No detail for " + name)
                page.locator("#close").click()
            if page.locator("#next").is_enabled():
                page.locator("#next").click()
                page.locator("#prev").click()
        page.locator("#views").get_by_text("Cases", exact=True).click()
        key = next(iter(report["classification"]["cases"]))
        page.fill("#query", key)
        page.select_option("#status", report["classification"]["cases"][key])
        if key not in page.locator("#body").inner_text():
            raise AssertionError("Missing filtered observation")
        page.locator("#views").get_by_text("Findings", exact=True).click()
        page.set_viewport_size({"width": 390, "height": 880})
        page.screenshot(path=destination / "mobile.png")
        if not page.evaluate("document.documentElement.scrollWidth <= innerWidth"):
            raise AssertionError("Page exceeds mobile viewport")
        runtime.close()
    if errors:
        raise RuntimeError(str(errors))
    return dict(run=report["id"], views=attempts, errors=errors)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--chromium", help="Use a local Chromium executable")
    args = parser.parse_args()
    print(json.dumps(exercise(args.folder, args.out, args.chromium), indent=2))
