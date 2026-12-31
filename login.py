"""Sign in to Meckano with a configured account and read the current clock status."""
import sys
import re
import subprocess

from playwright.sync_api import TimeoutError, sync_playwright

BASE = "https://app.meckano.co.il"
KEYCHAIN = ["/usr/bin/security", "find-generic-password", "-s", "mkano"]


def keychain(*options):
    return subprocess.check_output(
        [*KEYCHAIN, *options], text=True, stderr=subprocess.DEVNULL, timeout=60
    ).removesuffix("\n")


def launch(pw):
    return pw.chromium.launch(channel="chrome" if sys.platform == "darwin" else None)


def sign_in(page, account):
    page.goto(BASE + "/login", wait_until="domcontentloaded")
    form = page.locator("#loginForm")
    form.locator("input#email").wait_for()
    if page.url.split("#")[0] not in (BASE + "/login", BASE + "/login.php"):
        raise SystemExit("Unexpected login address. Stopped before filling credentials.")

    if account is None:
        if sys.platform != 'darwin':
            raise RuntimeError('Missing account')
        match = re.search(r'"acct"<blob>="([^"]+)"', keychain())
        if not match:
            raise SystemExit("Missing account in Keychain entry mkano.")
        email = match[1]
        password = keychain("-a", email, "-w")
    else:
        email, password = account.email, account.password
    form.locator("input#email").fill(email)
    form.locator("input#password").fill(password)
    form.locator("input#rememberMe").uncheck()
    form.locator("input[name=submit]:visible").click()
    page.wait_for_url(re.compile(re.escape(BASE) + r"/dashboard(?:[?#].*)?$"),
                      wait_until="domcontentloaded")


if __name__ == "__main__":
    from meckano_clock import main
    main(["status", *sys.argv[1:]])
