"""Save a Slack webhook and test real delivery with simulated attendance."""
from getpass import getpass
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from unittest.mock import patch
import time

from dotenv import set_key

import accounts
import meckano_clock as clock
import slack


def main():
    os.umask(0o077)
    accounts.settings(accounts.ENV)
    url = getpass('Paste the incoming webhook for #clock-ins (hidden), then press Return: ').strip()
    if not re.fullmatch(r'https://hooks\.slack\.com/services/[\w-]+/[\w-]+/[\w-]+', url):
        raise SystemExit('Invalid webhook format. No changes made.')
    set_key(accounts.ENV, 'SLACK_WEBHOOK_URL', url)
    if accounts.settings(accounts.ENV).get('SLACK_WEBHOOK_URL') != url:
        raise SystemExit('Could not verify the saved webhook.')
    print('Webhook saved. Sending four simulated events to Slack.')
    report = slack.report
    delivered = []

    def send(name, action, result):
        delivered.append(report(name, '[TEST] ' + action, result))
        print(action, result, '—', 'accepted by Slack' if delivered[-1] else 'delivery failed')

    with TemporaryDirectory() as directory, patch.object(clock, 'STATE', Path(directory)), \
            patch.object(clock, 'login'), patch.object(clock, 'notify'), \
            patch.object(clock, 'task', return_value=''), patch.object(clock, 'status') as status, \
            patch.object(clock, 'punch') as punch, patch.object(slack, 'report', send):
        for fail in (False, True):
            for command in ('in', 'out'):
                if delivered:
                    time.sleep(1.2)
                status.return_value = {'state': 'out' if command == 'in' else 'in'}
                punch.side_effect = TimeoutError if fail else None
                punch.return_value = {'state': command}
                if clock.execute(command, 'test.user', None) == fail:
                    raise SystemExit('Unexpected simulated attendance result.')
    if len(delivered) != 4 or not all(delivered):
        raise SystemExit('Webhook saved, but delivery was incomplete.')
    print('Slack accepted all four messages. Check #clock-ins for [TEST].')


if __name__ == '__main__':
    main()
