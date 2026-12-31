"""Meckano attendance via the dashboard. Run with status, in, out or tick."""
import argparse
import shutil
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
import slack
from accounts import accounts, desktop_user, task
from desktop import linux_idle

STATE = Path.home() / ".local/state/meckano-clock"
marker = STATE / "last-in"


OPENING = dt.time(8)
EVENING = dt.time(17)
CLOSING = dt.time(22)
AWAY = dt.timedelta(minutes=15)
LAST_CALL = dt.timedelta(minutes=10)  # Two ticks, so one failed attempt can retry.


def schedule(day, name):
    """Stable across cron invocations and restarts, independent per account and day."""
    rng = random.Random(f"{day.isoformat()}:{name}")
    start = rng.randrange(450, 540)  # 07:30 through 08:59
    end = rng.randrange(1080, 1200)  # 18:00 through 19:59
    return dt.time(*divmod(start, 60)), dt.time(*divmod(end, 60))


def scheduled_action(now, name, catch_up=False):
    if now.weekday() in (4, 5):
        return None
    start, end = schedule(now.date(), name)
    if start <= now.time() < (end if catch_up else dt.time(9)):
        return 'in'
    if end <= now.time() and (catch_up or now.time() < dt.time(20)):
        return 'out'
    return None


def scheduled_punch(now, name, entered, exited):
    """Return the action and the work date it belongs to."""
    today = now.date().isoformat()
    catch_up = sys.platform == 'darwin'
    if catch_up and exited < entered < today:
        return 'out', entered
    return scheduled_action(now, name, catch_up), today


def at(day, time):
    return dt.datetime.combine(day, time).astimezone()


def work_window(day):
    return at(day, OPENING), at(day, CLOSING)


def should_leave(now, last_active):
    """Meckano records the moment of the punch, so leave soon after activity stops."""
    evening, closing = at(now.date(), EVENING), at(now.date(), CLOSING)
    if now < evening:
        return False
    return now >= closing - LAST_CALL or now - last_active >= AWAY


def active(now):
    opening, cutoff = work_window(now.date())
    if now.weekday() in (4, 5) or not opening <= now < cutoff:
        return False
    if sys.platform == 'linux':
        idle = linux_idle()
        return idle is not None and idle < 300 and now - dt.timedelta(seconds=idle) >= opening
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


def confirm(page, done):
    """Wait for done() after a click, accepting the home declaration if it is asked."""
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
        if done():
            return
    raise RuntimeError("Could not confirm attendance")


def punch(page, target):
    switch = 'out' if target == 'in' else 'in'
    page.get_by_test_id('clock-switch-' + switch).wait_for()
    if status(page)['state'] != target:
        page.get_by_test_id('clock-dial').click()
        confirm(page, lambda: status(page)['state'] == target)
    return status(page)


def running_task(page):
    """The name of the running task, or '' when none is running."""
    response = page.request.get(login.BASE + '/clock/task', max_redirects=0,
                                headers={'Accept': 'application/json'})
    if response.status != 200 or not response.json().get('ok'):
        raise RuntimeError("Tasks unavailable")
    return (response.json().get('running') or {}).get('description', '')


def start_task(page, wanted):
    current = running_task(page)
    if current == wanted:
        return
    if current:
        raise Problem("Another task is already running in Meckano")
    picker = page.get_by_test_id('task-selector-picker')
    option = picker.locator('[data-option]').filter(
        has_text=re.compile(r'^\s*' + re.escape(wanted) + r'\s*$'))
    try:
        option.wait_for(state='attached')
    except login.TimeoutError:
        raise Problem("MECKANO_TASK is not in your Meckano task list") from None
    picker.get_by_test_id('dropdown-trigger').click()
    option.click()
    page.get_by_test_id('task-selector-start').click()
    confirm(page, lambda: running_task(page) == wanted)


def stop_task(page):
    if running_task(page):
        page.get_by_test_id('task-selector-stop').click()
        confirm(page, lambda: not running_task(page))


class Problem(Exception):
    """A problem whose message is safe to show."""


def read(path):
    return path.read_text() if path.exists() else ''


class Attendance:
    def __init__(self, name, command):
        self.name = name
        self.action = {'in': 'Check-in', 'out': 'Check-out'}.get(command, 'Attendance check')

    def success(self):
        slack.report(self.name, self.action, 'Success')
        self.action = 'Follow-up'

    def failed(self, reason):
        slack.report(self.name, self.action, f'Failed ({reason})')


def run(command, name, account, state, attendance):
    marker = state / 'last-in'
    left = state / 'last-out'
    seen = state / 'last-active'
    now = dt.datetime.now().astimezone()
    today = now.date().isoformat()
    tasked = state / 'last-task'
    wanted = task()
    leaving = False
    work_date = today
    if command == 'schedule':
        entered, exited = read(marker), read(left)

        def due(moment):
            return scheduled_punch(moment, name, entered, exited)

        action, work_date = due(now)
        if not action or exited == work_date:
            return
        leaving = action == 'out'
        if leaving and entered != work_date:
            return
        if not leaving and entered == today and (not wanted or read(tasked) == today):
            return
    if command == 'tick':
        if read(left) == today:
            return
        working = active(now)
        if working:
            seen.write_text(now.isoformat())
        if read(marker) == today:
            last_active = dt.datetime.fromisoformat(read(seen) or at(now.date(), OPENING).isoformat())
            leaving = should_leave(now, last_active)
            if not leaving and (not wanted or read(tasked) == today):
                return
        elif not working:
            return
    if leaving:
        attendance.action = 'Check-out'
    elif command == 'tick' and read(marker) == today:
        attendance.action = 'Task start'
    elif command in ('tick', 'schedule'):
        attendance.action = 'Check-in'
    for flag in ('DEBUG', 'PWDEBUG'):
        os.environ.pop(flag, None)
    with login.sync_playwright() as pw:
        browser = login.launch(pw)
        try:
            page = browser.new_page(service_workers='block')
            page.set_default_timeout(15000)
            login.sign_in(page, account)
            data = status(page)
            if command == 'status':
                print(name, data['state'], data.get('checkinAt') or '')
                return
            if command == 'schedule' and due(dt.datetime.now().astimezone()) != (action, work_date):
                return
            if command == 'out' or leaving:
                if data['state'] == 'in':
                    if command == 'tick' and leaving and now >= at(now.date(), CLOSING):
                        attendance.failed('past closing time, correct in Meckano')
                        left.write_text(today)
                        notify(f"{name} is still clocked in. Fix today's clock-out in Meckano")
                        return
                    if wanted:
                        attendance.action = 'Task stop'
                        stop_task(page)
                        attendance.action = 'Check-out'
                    punch(page, 'out')
                    attendance.success()
                    notify(f"{name} clocked out at {dt.datetime.now():%H:%M}")
                else:
                    print(name, 'Already clocked out')
                left.write_text(work_date)
                return
            started = command in ('tick', 'schedule') and read(marker) == today
            if command in ('tick', 'schedule') and not started:
                recent = page.get_by_test_id('dashboard-card-recent-reports')
                recent.get_by_text(re.compile(r'\d{2}\.\d{2}\.\d{4}')).first.wait_for()
                if now.strftime('%d.%m.%Y') in recent.inner_text():
                    marker.write_text(today)
                    if not wanted:
                        return
                    started = True
                elif command == 'schedule' and due(dt.datetime.now().astimezone()) != ('in', today):
                    return
                elif command == 'tick' and not active(dt.datetime.now().astimezone()):
                    return
            if started and data['state'] == 'out':
                tasked.write_text(today)  # Clocked out by hand, so there is nothing to report.
                return
            if data['state'] == 'in':
                if command in ('tick', 'schedule') and not started:
                    raise Problem("Still clocked in from an earlier day. Fix it in Meckano")
                if command == 'in':
                    print(name, 'Already clocked in', data.get('checkinAt'))
            else:
                attendance.action = 'Check-in'
                data = punch(page, 'in')
                attendance.success()
                marker.write_text(today)
                notify(f"{name} clocked in at {data.get('checkinAt')}")
            if wanted:
                attendance.action = 'Task start'
                start_task(page, wanted)
                attendance.action = 'Follow-up'
                tasked.write_text(today)
                print(name, 'Task running', flush=True)
        finally:
            browser.close()


def notify(message):
    print(dt.datetime.now().isoformat(timespec='seconds'), message, flush=True)
    if sys.platform == 'linux':
        if shutil.which('notify-send'):
            subprocess.run(['notify-send', 'Meckano clock', message], check=False)
        return
    subprocess.run(['/usr/bin/osascript', '-e', 'on run argv\n display notification (item 1 of argv) with title "Meckano clock"\nend run', message], check=False)


def execute(command, name, account):
    state = STATE if account is None else STATE / 'accounts' / name
    state.mkdir(parents=True, exist_ok=True)
    with (state / 'lock').open('w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        problem = state / 'problem'
        attendance = Attendance(name, command)
        try:
            run(command, name, account, state, attendance)
            marker = state / 'last-in'
            if command == 'tick' and marker.exists() and marker.read_text() == dt.date.today().isoformat():
                problem.unlink(missing_ok=True)
            return True
        except (Exception, SystemExit) as exc:
            if command != 'status':
                attendance.failed(str(exc) if isinstance(exc, Problem) else type(exc).__name__)
            # Playwright error messages may contain input values.
            message = (f"{name}: {exc}" if isinstance(exc, Problem)
                       else f"Check Meckano {name} {command} ({type(exc).__name__})")
            if not problem.exists() or problem.read_text() != message:
                problem.write_text(message)
                notify(message)
            else:
                print(message, file=sys.stderr)
            return False


def main(argv=None):
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument('command', choices=['status', 'in', 'out', 'tick', 'users', 'schedule', 'preview'], nargs='?', default='status')
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--user')
    group.add_argument('--all', action='store_true')
    args = parser.parse_args(argv)
    configured = accounts()
    if args.command == 'users':
        print(*configured, sep='\n')
        return
    batch = args.command in ('schedule', 'preview')
    if args.all and not batch and args.command != 'status':
        parser.error('--all is for status, schedule or preview')
    if args.command == 'tick' and args.user:
        parser.error('tick uses the current desktop username')
    names = list(configured) if args.all or (batch and not args.user) else [args.user or desktop_user()]
    if any(name not in configured for name in names):
        parser.error('No matching account. Check users or MECKANO_USERS.')
    if args.command == 'preview':
        day = dt.date.today()
        while day.weekday() in (4, 5):
            day += dt.timedelta(days=1)
        for name in names:
            start, end = schedule(day, name)
            print(f"{day} {name} in {start:%H:%M} out {end:%H:%M}")
        return
    results = [execute(args.command, name, configured[name]) for name in names]
    if not all(results):
        raise SystemExit(1)


if __name__ == '__main__':
    main()
