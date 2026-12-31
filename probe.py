"""Read-only Meckano probe. Use --login once for interactive sign-in."""
from pathlib import Path
from sys import argv
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright

base = "https://app.meckano.co.il"
profile = Path.home() / "Library/Application Support/MeckanoProbe"
profile.mkdir(mode=0o700, parents=True, exist_ok=True)

def check(engine, interactive=False):
    context = engine.chromium.launch_persistent_context(
        profile, channel="chrome", headless=not interactive, service_workers="block")
    try:
        context.route("**/api/v1/times-entries/**", lambda route: route.abort())
        page = context.pages[0]
        page.goto(base + "/dashboard", wait_until="domcontentloaded")
        print(urlsplit(page.url).path, page.title(),flush=True)
        if interactive and urlsplit(page.url).path in ("/login", "/login.php"):
            print("Sign in to Meckano in Chrome.", flush=True)
            page.wait_for_url(base + "/dashboard**", timeout=300000)
        if urlsplit(page.url).path in ("/login", "/login.php"):
            print("Meckano login required.", flush=True)
            button = page.frame_locator('#googleSignUp iframe').get_by_role('button')
            with context.expect_page(timeout=15000) as popup:
                button.click(timeout=15000)
            auth = popup.value
            auth.wait_for_url("https://accounts.google.com/**",timeout=15000)
            auth.wait_for_load_state('domcontentloaded')
            auth.locator("body").filter(has_text=" ").first.wait_for(timeout=12000)
            print("Google requires sign-in." if urlsplit(auth.url).path.endswith("/identifier") else "Google interaction required.")
            return False
        response = context.request.get(base + "/clock", headers={"Accept":"application/json"},max_redirects=0)
        ok = response.status == 200 and "application/json" in response.headers.get("content-type","") and response.json().get("state") in ("in","out")
        print("Authenticated clock status verified." if ok else "Clock status unavailable.")
        return ok
    finally:
        context.close()

with sync_playwright() as engine:
    if "--login" in argv and not check(engine, True):
        raise SystemExit(1)
    raise SystemExit(0 if check(engine) else 1)
