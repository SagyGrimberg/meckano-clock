# Meckano clock

Playwright clock-in and clock-out for Linux desktops and macOS. When Meckano asks for a work-from-home declaration the script checks it automatically. Only use this where the declaration is accurate.

## Linux desktop

Use a systemd desktop with X11 or GNOME Wayland. The timer expects the repository at `~/meckano-clock`. For Debian or Ubuntu, run these commands from the clone.

```sh
sudo apt-get install python3-venv libatomic1 libglib2.0-bin libnotify-bin xprintidle
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m playwright install --with-deps chromium --only-shell
(umask 077 && cp -n .env.example .env)
id -un
nano .env
```

Use the output of `id -un` as the scheduled account name. For example, if your desktop login is alice, a two-account file looks like this.

```dotenv
MECKANO_USERS=alice,bob
alice_EMAIL=alice@example.com
alice_PASSWORD='replace-me'
bob_EMAIL=bob@example.com
bob_PASSWORD='replace-me'
```

Replace the sample credentials and remove unused accounts. Names are case sensitive. Variable interpolation is disabled. The file contains plaintext passwords. Keep it owned by your user with mode 600. Anyone with access to the file can use every account listed. On a shared computer give each Linux user a private clone and file with only accounts they may access.

## Commands

```sh
.venv/bin/python meckano_clock.py users
.venv/bin/python meckano_clock.py status --all
.venv/bin/python meckano_clock.py status --user bob
.venv/bin/python -m unittest
```

Status opens a fresh browser for each account. Tests use local fixtures. Run `.venv/bin/python meckano_clock.py in --user alice` for an immediate real clock-in if currently out, or `out` for a clock-out. With no account option, commands select the desktop username. Only status supports `--all`.

## Schedule

To check idle detection before enabling the timer, run the following from a desktop terminal. Expect a number of seconds while active. A missing or locked session returns `None`. An unavailable idle provider prevents clock-in.

```sh
.venv/bin/python -c 'from desktop import linux_idle; print(linux_idle())'
```

The timer runs a real `tick` every five minutes. It checks only the account matching the local desktop username. A tick requires an active unlocked local session with less than five minutes of inactivity. Sunday through Thursday it clocks in at your first activity after 08:00 local time. From 17:00 it clocks out once you have been away for 15 minutes, and at 21:50 if you are still working. Meckano records the time of the punch, so a computer that sleeps before then misses the clock-out and you get a notification to fix it. Recent reports and per-account markers under `~/.local/state/meckano-clock` prevent repeat scheduled entries. After a clock-out the timer does nothing until the next day.

```sh
mkdir -p ~/.config/systemd/user
cp meckano-clock.service meckano-clock.timer ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now meckano-clock.timer
systemctl --user list-timers meckano-clock.timer
journalctl --user -u meckano-clock.service -n 20
```

Disable with `systemctl --user disable --now meckano-clock.timer`. For another clone location adjust both paths in the service before installing.

## Existing Mac setup

Use Google Chrome and install requirements in the virtual environment. The existing launch agent runs the same tick command. When no .env exists on macOS, the original mkano Keychain entry and existing state still work. Linux always requires .env.
