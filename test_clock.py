import datetime as dt
import tempfile
import unittest
from unittest.mock import MagicMock, patch
import meckano_clock as clock


class ClockTests(unittest.TestCase):
    @patch.object(clock.sys, 'platform', 'darwin')
    def test_activity(self):
        with patch.object(clock.subprocess, 'check_output') as read:
            day = dt.date(2026, 12, 31)
            start, end = clock.work_window(day)
            self.assertFalse(clock.active(end))
            self.assertFalse(clock.active(start + dt.timedelta(days=1)))
            read.return_value = b'"HIDIdleTime" = 300000000000'
            self.assertFalse(clock.active(start + dt.timedelta(hours=1)))
            for locked in (True, False):
                read.side_effect = [b'"HIDIdleTime" = 0', clock.plistlib.dumps({
                    'IOConsoleUsers': [{'kCGSSessionOnConsoleKey': True,
                                        'CGSSessionScreenIsLocked': locked}]})]
                self.assertEqual(clock.active(start), not locked)

    def test_dashboard(self):
        with clock.login.sync_playwright() as pw:
            browser = clock.login.launch(pw)
            page = browser.new_page()
            page.set_default_timeout(2000)
            for prompt in (True, False):
                page.set_content("""
                <span data-testid="clock-switch-out">out</span>
                <button data-testid="clock-dial" onclick="count++; if (ask) panel.hidden=false; else done=true">Go</button>
                <div id="panel" hidden><label><input type="checkbox" id="home" data-testid="clock-disclaimer-check">הרני מצהיר/ה כי אני עובד/ת מהבית</label>
                <button onclick="done=home.checked">אישור</button></div>
                """)
                page.evaluate('askFlag => {window.ask=askFlag; window.count=0; window.done=false}', prompt)
                def read(p):
                    return {'state': 'in' if p.evaluate('done') else 'out'}
                with patch.object(clock, 'status', read):
                    for _ in range(2):
                        self.assertEqual(clock.punch(page, 'in')['state'], 'in')
                self.assertEqual(page.evaluate('count'), 1)
                self.assertEqual(page.locator('#home').is_checked(), prompt)
            browser.close()


    def test_punch_out(self):
        with clock.login.sync_playwright() as pw:
            browser = clock.login.launch(pw)
            page = browser.new_page()
            page.set_default_timeout(2000)
            page.set_content("""
            <span data-testid="clock-switch-in">in</span>
            <button data-testid="clock-dial" onclick="done=true">Go</button>
            <div hidden><input type="checkbox" data-testid="clock-disclaimer-check"></div>
            """)
            page.evaluate('window.done=false')
            with patch.object(clock, 'status',
                              lambda p: {'state': 'out' if p.evaluate('done') else 'in'}):
                self.assertEqual(clock.punch(page, 'out')['state'], 'out')
            browser.close()

    def tick(self, state, time, working, server, command="tick", wanted=""):
        """Run one tick at a time today against a fake Meckano; return the punches."""
        now = clock.at(dt.date(2026, 12, 31), dt.time.fromisoformat(time))
        punches = []

        def punch(page, target):
            punches.append(target)
            server['state'] = target
            return dict(server)

        class Clock(dt.datetime):
            @classmethod
            def now(cls, tz=None):
                return now
        fake = MagicMock(wraps=dt, datetime=Clock)
        recent = '31.12.2026' if server.get('today') else '30.12.2026'
        with patch.object(clock, 'dt', fake), patch.object(clock, 'active', return_value=working), \
                patch.object(clock, 'punch', punch), patch.object(clock, 'notify') as notify, \
                patch.object(clock, 'status', lambda page: dict(server)), \
                patch.object(clock, 'task', return_value=wanted), \
                patch.object(clock, 'start_task', lambda page, name: punches.append(name)), \
                patch.object(clock, 'stop_task', lambda page: punches.append('stop')), \
                patch.object(clock, 'login') as login:
            browser = login.launch.return_value
            browser.new_page.return_value.get_by_test_id.return_value.inner_text.return_value = recent
            with patch.object(clock.slack, 'report') as self.report:
                clock.run(command, 'alice', None, state, clock.Attendance('alice', command))
            self.notified = notify.call_count
        return punches

    def test_slack_punches(self):
        with tempfile.TemporaryDirectory() as directory:
            state, server = clock.Path(directory), {'state': 'out'}
            self.tick(state, '09:00', True, server)
            self.report.assert_called_once_with('alice', 'Check-in', 'Success')
            self.tick(state, '09:05', True, server)
            self.report.assert_not_called()
            self.tick(state, '17:30', False, server)
            self.report.assert_called_once_with('alice', 'Check-out', 'Success')

    def test_daily_schedule(self):
        day = dt.date(2026, 12, 31)
        slots = [clock.schedule(day, name) for name in ('alice', 'bob')]
        self.assertNotEqual(*slots)
        self.assertEqual(slots[0], clock.schedule(day, 'alice'))
        self.assertNotEqual(slots[0], clock.schedule(day - dt.timedelta(days=1), 'alice'))
        for start, end in slots:
            self.assertTrue(dt.time(7, 30) <= start < dt.time(9))
            self.assertTrue(dt.time(18) <= end < dt.time(20))
        for offset in (1, 2):
            for slot in slots[0]:
                self.assertIsNone(clock.scheduled_action(clock.at(day + dt.timedelta(days=offset), slot), 'alice'))

    def test_schedule_without_desktop(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(
                clock, 'schedule', return_value=(dt.time(7, 30), dt.time(18, 30))):
            state, server = clock.Path(directory), {'state': 'out'}
            for time, expected in [('07:29', []), ('07:30', ['in']), ('08:10', []),
                                   ('18:29', []), ('18:33', ['out']), ('19:00', [])]:
                with self.subTest(time):
                    self.assertEqual(self.tick(state, time, False, server, 'schedule'), expected)

    @patch.object(clock.sys, 'platform', 'darwin')
    @patch.object(clock, 'schedule', return_value=(dt.time(7, 34), dt.time(18, 16)))
    def test_mac_wake(self, schedule):
        with tempfile.TemporaryDirectory() as directory:
            state, server = clock.Path(directory), {'state': 'out'}
            for time, expected in [('07:33', []), ('11:52', ['in', 'work']), ('12:00', []),
                                   ('18:15', []), ('23:30', ['stop', 'out']), ('23:31', [])]:
                with self.subTest(time):
                    self.assertEqual(self.tick(state, time, False, server, 'schedule', 'work'), expected)
                    if expected:
                        self.report.assert_called_once_with('alice', 'Check-in' if 'in' in expected
                                                            else 'Check-out', 'Success')
        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(self.tick(clock.Path(directory), '18:17', False,
                                       {'state': 'out'}, 'schedule'), [])

    @patch.object(clock.sys, 'platform', 'darwin')
    def test_mac_overnight_checkout(self):
        with tempfile.TemporaryDirectory() as directory:
            state, server = clock.Path(directory), {'state': 'in'}
            (state / 'last-in').write_text('2026-12-30')
            self.assertEqual(self.tick(state, '10:00', False, server, 'schedule'), ['out'])
            self.assertEqual((state / 'last-out').read_text(), '2026-12-30')
            self.assertEqual(self.tick(state, '10:01', False, server, 'schedule'), ['in'])
            friday = dt.datetime(2027, 1, 1, 4)
            self.assertEqual(clock.scheduled_punch(friday, 'alice', '2026-12-31', ''), ('out', '2026-12-31'))
            self.assertIsNone(clock.scheduled_punch(friday, 'alice', '2026-12-31', '2026-12-31')[0])

    @patch.object(clock.sys, 'platform', 'linux')
    def test_schedule_cutoffs_and_missing_checkin(self):
        with tempfile.TemporaryDirectory() as directory:
            state = clock.Path(directory)
            self.assertEqual(self.tick(state, '09:00', False, {'state': 'out'}, 'schedule'), [])
            self.assertEqual(self.tick(state, '19:59', False, {'state': 'in'}, 'schedule'), [])
            (state / 'last-in').write_text('2026-12-31')
            self.assertEqual(self.tick(state, '20:00', False, {'state': 'in'}, 'schedule'), [])

    def test_day(self):
        with tempfile.TemporaryDirectory() as directory:
            state, server = clock.Path(directory), {'state': 'out'}
            for time, working, expected in [
                    ('08:55', False, []), ('09:10', True, ['in']), ('12:00', True, []),
                    ('13:00', False, []), ('17:30', True, []), ('17:40', False, []),
                    ('17:45', False, ['out']), ('18:30', True, [])]:
                with self.subTest(time):
                    self.assertEqual(self.tick(state, time, working, server), expected)

    def test_late_evening(self):
        for time, expected in [('21:45', []), ('21:50', ['out']), ('22:05', [])]:
            with self.subTest(time), tempfile.TemporaryDirectory() as directory:
                state = clock.Path(directory)
                (state / 'last-in').write_text('2026-12-31')
                (state / 'last-active').write_text(
                    clock.at(dt.date(2026, 12, 31), dt.time(21, 40)).isoformat())
                self.assertEqual(self.tick(state, time, time < '22', {'state': 'in'}), expected)
                self.assertEqual(self.notified, len(expected) or int(time > '22'))

    def test_task(self):
        with tempfile.TemporaryDirectory() as directory:
            state, server = clock.Path(directory), {'state': 'out'}
            for time, working, expected in [
                    ('09:10', True, ['in', 'work']), ('12:00', True, []), ('17:30', False, ['stop', 'out'])]:
                with self.subTest(time):
                    self.assertEqual(self.tick(state, time, working, server, wanted='work'), expected)
        with tempfile.TemporaryDirectory() as directory:
            # Clocked in by hand: only the task is added.
            state, server = clock.Path(directory), {'state': 'in', 'today': True}
            self.assertEqual(self.tick(state, '09:10', True, server, wanted='work'), ['work'])
            self.assertEqual(self.tick(state, '09:15', True, server, wanted='work'), [])
        with tempfile.TemporaryDirectory() as directory, patch.object(
                clock, 'schedule', return_value=(dt.time(7, 30), dt.time(18, 30))):
            state, server = clock.Path(directory), {'state': 'out'}
            self.assertEqual(self.tick(state, '07:30', False, server, 'schedule', 'work'), ['in', 'work'])
            self.assertEqual(self.tick(state, '07:31', False, server, 'schedule', 'work'), [])
            (state / 'last-task').unlink()  # Retry an incomplete task start.
            self.assertEqual(self.tick(state, '07:32', False, server, 'schedule', 'work'), ['work'])
            self.assertEqual(self.tick(state, '18:30', False, server, 'schedule', 'work'), ['stop', 'out'])

    def test_task_setting(self):
        import accounts
        with tempfile.TemporaryDirectory() as directory:
            path = clock.Path(directory) / '.env'
            self.assertEqual(accounts.task(path), '')
            path.write_text("MECKANO_TASK='1 - רשות - 5'\n")
            path.chmod(0o600)
            self.assertEqual(accounts.task(path), '1 - רשות - 5')
            with patch.object(accounts.sys, 'platform', 'darwin'):
                self.assertEqual(list(accounts.accounts(path).values()), [None])

    def test_open_earlier_day(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(clock.Problem):
                self.tick(clock.Path(directory), '09:10', True, {'state': 'in'})


class LinuxTests(unittest.TestCase):
    @patch.object(clock.sys, 'platform', 'linux')
    def test_linux_activity(self):
        import desktop
        start, _ = clock.work_window(dt.date(2026, 12, 31))
        now = start + dt.timedelta(hours=1)
        session = f'User={clock.os.getuid()}\nActive=yes\nRemote=no\nLockedHint=no\nIdleHint=no\nType='
        with patch.object(desktop, 'output') as read:
            for kind, idle, expected in [('x11', '299999', True), ('x11', '300000', False),
                                         ('wayland', '(uint64 1234,)', True)]:
                read.side_effect = ['2', session + kind, idle]
                self.assertEqual(clock.active(now), expected)
            for field in ('LockedHint=no', 'Remote=no', 'Active=yes', 'IdleHint=no'):
                read.side_effect = ['2', session.replace(field, '') + 'x11']
                self.assertFalse(clock.active(now))

    def test_env(self):
        import accounts
        with tempfile.TemporaryDirectory() as directory:
            path = clock.Path(directory) / '.env'
            path.write_text(accounts.ENV.with_name('.env.example').read_text().replace(
                'replace-me', 'test # ${HOME}'))
            path.chmod(0o600)
            users = accounts.accounts(path)
            self.assertEqual(list(users), ['alice', 'bob'])
            self.assertEqual(users['bob'].password, 'test # ${HOME}')
            self.assertNotIn('HOME', repr(users))
            path.chmod(0o644)
            with self.assertRaises(SystemExit):
                accounts.accounts(path)
            path.chmod(0o600)
            path.write_text(path.read_text().replace('bob@', 'alice@'))
            with self.assertRaises(SystemExit):
                accounts.accounts(path)

    @patch.object(clock, 'desktop_user', return_value='alice')
    @patch.object(clock, 'accounts', return_value={'alice': 1, 'bob': 2})
    @patch.object(clock, 'execute', return_value=True)
    def test_selection(self, execute, *_):
        clock.main(['tick'])
        execute.assert_called_once_with('tick', 'alice', 1)
        clock.main(['in', '--user', 'bob'])
        execute.assert_called_with('in', 'bob', 2)
        execute.reset_mock()
        with patch('builtins.print') as output:
            clock.main(['preview'])
            self.assertEqual(output.call_count, 2)
            execute.assert_not_called()
        clock.main(['schedule'])
        self.assertEqual([call.args for call in execute.call_args_list],
                         [('schedule', 'alice', 1), ('schedule', 'bob', 2)])
        execute.reset_mock()
        execute.side_effect = [False, True]
        with self.assertRaises(SystemExit):
            clock.main(['status', '--all'])
        self.assertEqual(execute.call_count, 2)
        with patch('sys.stderr'):
            for args in (['in', '--all'], ['tick', '--user', 'bob'], ['in', '--user', 'unknown']):
                with self.assertRaises(SystemExit):
                    clock.main(args)
        self.assertEqual(execute.call_count, 2)

    def test_two_isolated_logins(self):
        from accounts import Account
        with clock.login.sync_playwright() as pw:
            browser = clock.login.launch(pw)
            for name in ('alice', 'bob'):
                page = browser.new_page()
                page.set_default_timeout(3000)
                self.assertEqual(page.context.cookies(), [])
                page.route('**/*', lambda route: route.fulfill(
                    content_type='text/html', body="""
                    <form id="loginForm">
                    <input id="email"><input id="password" type="password">
                    <input id="rememberMe" type="checkbox" checked>
                    <input type="button" name="submit" onclick="
                    if (!rememberMe.checked && password.value === email.value + '#')
                    {document.cookie='who='+email.value;location.href='/dashboard'}">
                    </form>"""))
                email = name + '@example.com'
                clock.login.sign_in(page, Account(name, email, email + '#'))
                self.assertEqual(page.context.cookies()[0]['value'], email)
                page.close()
            browser.close()


class SlackTests(unittest.TestCase):
    @patch.object(clock.slack, 'report')
    @patch.object(clock, 'notify')
    @patch.object(clock, 'login')
    @patch.object(clock, 'task', return_value='')
    def test_each_failed_attempt(self, task, login, notify, report):
        login.sign_in.side_effect = RuntimeError('sensitive input')
        with tempfile.TemporaryDirectory() as directory, patch.object(
                clock, 'STATE', clock.Path(directory)), patch('sys.stderr'):
            for _ in range(2):
                self.assertFalse(clock.execute('out', 'alice', None))
            self.assertEqual(notify.call_count, 1)
            self.assertEqual([c.args for c in report.call_args_list],
                             [('alice', 'Check-out', 'Failed (RuntimeError)')] * 2)

    @patch.object(clock.slack, 'settings')
    @patch.object(clock.slack, 'HTTPSConnection')
    def test_webhook(self, connect, settings):
        import json
        settings.return_value = {'SLACK_WEBHOOK_URL': 'https://hooks.slack.com/services/T/B/secret'}
        connection = connect.return_value
        response = connection.getresponse.return_value
        response.status, response.read.return_value = 200, b'ok'
        clock.slack.report('alice.smith', 'Check-in', 'Success')
        method, path, body, headers = connection.request.call_args.args
        self.assertEqual((method, path), ('POST', '/services/T/B/secret'))
        self.assertEqual(json.loads(body), {'text': 'Meckano · AS · Check-in · Success'})
        connection.request.side_effect = TimeoutError('secret')
        with patch('sys.stderr') as errors:
            clock.slack.report('alice.smith', 'Check-out', 'Success')
            self.assertNotIn('secret', str(errors.write.call_args_list))
            errors.write.assert_called()

    @patch.object(clock.slack, 'settings', return_value={})
    @patch.object(clock.slack, 'HTTPSConnection')
    def test_requires_webhook(self, connect, settings):
        with patch('sys.stderr'):
            clock.slack.report('alice', 'Check-in', 'Success')
        connect.assert_not_called()
