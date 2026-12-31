"""Post only initials and predefined attendance events to an incoming webhook."""
from http.client import HTTPSConnection
import json
import re
import sys

from accounts import ENV, settings


def report(name, action, result):
    initials = ''.join(part[0].upper() for part in re.split(r'[._-]+', name) if part)
    text = f"Meckano · {initials or '?'} · {action} · {result}"
    try:
        url = (settings(ENV).get('SLACK_WEBHOOK_URL') or '').strip()
        if not re.fullmatch(r'https://hooks\.slack\.com/services/[\w-]+/[\w-]+/[\w-]+', url):
            print('Slack notification skipped. Set SLACK_WEBHOOK_URL in .env.', file=sys.stderr)
            return
        connection = HTTPSConnection('hooks.slack.com', timeout=5)
        try:
            connection.request('POST', url.removeprefix('https://hooks.slack.com'),
                               json.dumps({'text': text}), {'Content-Type': 'application/json'})
            response = connection.getresponse()
            if response.status != 200 or response.read().strip() != b'ok':
                print(f'Slack notification rejected (HTTP {response.status})', file=sys.stderr)
            else:
                return True
        finally:
            connection.close()
    except (Exception, SystemExit) as exc:
        # Never log the webhook path or let a delivery failure trigger another punch.
        print(f'Slack notification failed ({type(exc).__name__})', file=sys.stderr)
