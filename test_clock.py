import datetime as dt
import unittest
from unittest.mock import patch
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
        import tempfile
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
