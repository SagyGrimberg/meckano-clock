import datetime as dt
import unittest
from unittest.mock import patch
import meckano_clock as clock


class ClockTests(unittest.TestCase):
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
            browser = pw.chromium.launch(channel='chrome')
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
