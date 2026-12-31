"""Sign in to Meckano with macOS Keychain and read the current clock status."""
import os
import re
import subprocess

from playwright.sync_api import Error, sync_playwright

BASE = "https://app.meckano.co.il"
KEYCHAIN = ["/usr/bin/security", "find-generic-password", "-s", "mkano"]


def keychain(*options):
    return subprocess.check_output(
        [*KEYCHAIN, *options], text=True, stderr=subprocess.DEVNULL, timeout=60
    ).removesuffix("\n")


def sign_in(page):
    page.goto(BASE + "/login", wait_until="domcontentloaded")
    form = page.locator("#loginForm")
    form.locator("input#email").wait_for()
    if page.url.split("#")[0] not in (BASE + "/login", BASE + "/login.php"):
        raise SystemExit("Unexpected login address. Stopped before filling credentials.")

    account = re.search(r'"acct"<blob>="([^"]+)"', keychain())
    if not account:
        raise SystemExit("Missing account in Keychain entry mkano.")
    form.locator("input#email").fill(account[1])
    form.locator("input#password").fill(keychain("-a", account[1], "-w"))
    form.locator("input#rememberMe").uncheck()
    form.locator("input[name=submit]:visible").click()
    page.wait_for_url(re.compile(re.escape(BASE) + r"/dashboard(?:[?#].*)?$"),
                      wait_until="domcontentloaded")


def report():
    # Playwright debug logs can contain field values.
    os.environ.pop("DEBUG", None)
    os.environ.pop("PWDEBUG", None)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome")
        try:
            page = browser.new_page(service_workers="block")
            page.set_default_timeout(20000)
            page.route("**/api/v1/times-entries/**", lambda route: route.abort())
            sign_in(page)
            response = page.request.get(BASE + "/clock", max_redirects=0,
                                        headers={"Accept": "application/json"})
            if response.status != 200 or "application/json" not in response.headers.get("content-type", ""):
                raise SystemExit("Dashboard reached but clock status unavailable.")
            data = response.json()
            if not isinstance(data, dict) or data.get("state") not in ("in", "out"):
                raise SystemExit("Unrecognized clock status.")
            print(f"Meckano login verified. Clocked {data['state']}.")
        finally:
            browser.close()


if __name__ == "__main__":
    try:
        report()
    except (subprocess.SubprocessError, OSError):
        raise SystemExit("Could not read macOS Keychain entry mkano.") from None
    except (Error, ValueError):
        # Playwright errors may include the value passed to fill().
        raise SystemExit("Could not verify sign-in or clock status. Check for a login challenge.") from None
