"""Read active local Linux desktop session and idle time."""
import os
import re
import subprocess


def output(*args):
    return subprocess.check_output(args, text=True, timeout=5).strip()


def linux_idle():
    uid = str(os.getuid())
    session = output('loginctl', 'show-user', uid, '-p', 'Display', '--value')
    if not session:
        return None
    info = dict(line.split('=', 1) for line in
                output('loginctl', 'show-session', session).splitlines() if '=' in line)
    required = {'User': uid, 'Active': 'yes', 'Remote': 'no',
                'LockedHint': 'no', 'IdleHint': 'no'}
    if any(info.get(key) != value for key, value in required.items()):
        return None
    if info.get('Type') == 'x11':
        millis = int(output('xprintidle'))
    elif info.get('Type') == 'wayland':
        reply = output('gdbus', 'call', '--session', '--dest', 'org.gnome.Mutter.IdleMonitor',
                       '--object-path', '/org/gnome/Mutter/IdleMonitor/Core',
                       '--method', 'org.gnome.Mutter.IdleMonitor.GetIdletime')
        match = re.fullmatch(r'\(uint64 (\d+),\)', reply)
        if not match:
            raise RuntimeError('Unknown Mutter idle response')
        millis = int(match[1])
    else:
        return None
    return millis / 1000 if millis >= 0 else None
