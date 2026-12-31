"""Meckano attendance via the dashboard. Run with status, in or tick."""
import datetime as dt
import fcntl
import os
from pathlib import Path
import plistlib
import random
import re
import subprocess
import sys

import login

STATE = Path.home() / ".local/state/meckano-clock"
MARKER = STATE / "last-in"


def work_window(day):
    # Same deterministic daily boundaries as shapes_clock.work_window.
    rng = random.Random(day.isoformat())
    midnight = dt.datetime.combine(day, dt.time()).astimezone()
    return (midnight + dt.timedelta(hours=8, minutes=23, seconds=rng.randint(0, 1020)),
            midnight + dt.timedelta(hours=19, minutes=20, seconds=rng.randint(0, 1200)))


def active(now):
    opening, cutoff = work_window(now.date())
    if now.weekday() in (4, 5) or not opening <= now < cutoff:
        return False
    output = subprocess.check_output(['/usr/sbin/ioreg', '-c', 'IOHIDSystem'])
    idle = re.search(rb'"HIDIdleTime" = (\d+)', output)
    if not idle:
        raise RuntimeError("Mac activity unavailable")
    duration = dt.timedelta(seconds=int(idle[1]) / 1e9)
    if duration >= dt.timedelta(minutes=5) or now - duration < opening:
        return False
    root = plistlib.loads(subprocess.check_output(['/usr/sbin/ioreg', '-n', 'Root', '-d1', '-a']))
    return any(s.get('kCGSSessionOnConsoleKey') and not s.get('CGSSessionScreenIsLocked')
               for s in root['IOConsoleUsers'])


def status(page):
    response = page.request.get(login.BASE + '/clock', max_redirects=0,
                                headers={'Accept': 'application/json'})
    if response.status != 200 or 'application/json' not in response.headers.get('content-type', ''):
        raise RuntimeError("Clock unavailable")
    data = response.json()
    if data.get('state') not in ('in', 'out'):
        raise RuntimeError("Unknown clock state")
    return data


def punch(page, target):
    switch = 'out' if target == 'in' else 'in'
    page.get_by_test_id('clock-switch-' + switch).wait_for()
    if status(page)['state'] == target:
        return status(page)
    page.get_by_test_id('clock-dial').click()
    box = page.get_by_test_id('clock-disclaimer-check')
    confirmed = False
    for _ in range(20):
        page.wait_for_timeout(500)
        if not confirmed and box.is_visible():
            label = box.locator('..')
            if 'עובד/ת מהבית' not in label.inner_text():
                raise RuntimeError("Unexpected declaration")
            box.check()
            if not box.is_checked():
                raise RuntimeError("Home declaration unavailable")
            page.get_by_text('אישור', exact=True).filter(visible=True).click()
            confirmed = True
        data = status(page)
        if data['state'] == target:
            return data
    raise RuntimeError("Could not confirm attendance")


def run(command):
    now = dt.datetime.now().astimezone()
    today = now.date().isoformat()
    if command == 'tick':
        if MARKER.exists() and MARKER.read_text() == today:
            return
        if not active(now):
            return
    for name in ('DEBUG', 'PWDEBUG'):
        os.environ.pop(name, None)
    with login.sync_playwright() as pw:
        browser = pw.chromium.launch(channel='chrome')
        try:
            page = browser.new_page(service_workers='block')
            page.set_default_timeout(15000)
            login.sign_in(page)
            data = status(page)
            if command == 'status':
                print(data['state'], data.get('checkinAt') or '')
                return
            if command == 'tick':
                recent = page.get_by_test_id('dashboard-card-recent-reports')
                recent.get_by_text(re.compile(r'\d{2}\.\d{2}\.\d{4}')).first.wait_for()
                if now.strftime('%d.%m.%Y') in recent.inner_text():
                    MARKER.write_text(today)
                    return
                if not active(dt.datetime.now().astimezone()):
                    return
            if data['state'] == 'in':
                print('Already clocked in', data.get('checkinAt'))
                return
            data = punch(page, 'in')
            MARKER.write_text(today)
            notify(f"Clocked in at {data.get('checkinAt')}")
        finally:
            browser.close()


def notify(message):
    print(dt.datetime.now().isoformat(timespec='seconds'), message, flush=True)
    subprocess.run(['/usr/bin/osascript', '-e', 'on run argv\n display notification (item 1 of argv) with title "Meckano clock"\nend run', message], check=False)


if __name__ == '__main__':
    os.umask(0o077)
    STATE.mkdir(parents=True, exist_ok=True)
    command = sys.argv[1] if len(sys.argv) == 2 else 'status'
    if command not in {'status', 'tick', 'in'}:
        raise SystemExit('Use status, tick or in')
    with (STATE / 'lock').open('w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        problem = STATE / 'problem'
        try:
            run(command)
            if command == "tick" and MARKER.exists() and MARKER.read_text() == dt.date.today().isoformat():
                problem.unlink(missing_ok=True)
        except (Exception, SystemExit) as exc:
            # Never log Playwright input values.
            message = f"Check Meckano {command} ({type(exc).__name__})"
            if not problem.exists() or problem.read_text() != message:
                problem.write_text(message)
                notify(message)
            raise SystemExit(message) from None
