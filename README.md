# Meckano clock

Playwright clock-in and clock-out for Linux desktops and macOS. When Meckano asks for a work-from-home declaration the script checks it automatically. Only use this where the declaration is accurate.

## Linux setup

Use cron for all configured accounts or the desktop timer for one active user. Both examples expect the repository at `~/meckano-clock`. For Debian or Ubuntu, run these commands from the clone.

```sh
sudo apt-get install python3-venv libatomic1 cron util-linux
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m playwright install --with-deps chromium --only-shell
(umask 077 && cp -n .env.example .env)
nano .env
```

List the accounts in `MECKANO_USERS`. Only the desktop timer requires a name matching `id -un`.

```dotenv
MECKANO_USERS=alice,bob
alice_EMAIL=alice@example.com
alice_PASSWORD='replace-me'
bob_EMAIL=bob@example.com
bob_PASSWORD='replace-me'
```

Replace the sample credentials and remove unused accounts. Names are case sensitive. Variable interpolation is disabled. The file contains plaintext passwords. Keep it owned by your user with mode 600. Anyone with access to the file can use every account listed. On a shared computer give each Linux user a private clone and file with only accounts they may access.

## Slack notifications

Create a Slack incoming webhook for the channel that should receive attendance events.
Put its URL in `SLACK_WEBHOOK_URL` in the private `.env` on the machine running the clock.
Slack binds the channel to the webhook. The next run picks up the setting.

Each successful punch and each failed attempt sends a message such as
`Meckano · AS · Check-in · Success`. Initials come from the account alias
(`alice.smith` gives `AS`, `alice` gives `A`). Failures include the step and a
safe reason. Status queries, idle runs and already recorded punches stay quiet.
A missing webhook or delivery error is logged locally and attendance continues.

## Task

Set `MECKANO_TASK` in `.env` to the exact task name shown in Meckano to report it for every account listed. The task starts right after clock-in and stops right before clock-out. Leave it empty to report no task. It applies to `tick`, `in`, `out` and `schedule`.

```dotenv
MECKANO_TASK='1 - Example project - 12345'
```

## Commands

```sh
.venv/bin/python meckano_clock.py users
.venv/bin/python meckano_clock.py status --all
.venv/bin/python meckano_clock.py status --user bob
.venv/bin/python -m unittest
```

Status opens a fresh browser for each account. Tests use local fixtures. Run `.venv/bin/python meckano_clock.py in --user alice` for an immediate real clock-in if currently out, or `out` for a clock-out. With no account option, commands select the desktop username. Manual punches operate on one account at a time.

## Random schedule on Linux

Run on an always-on host with the desired local timezone. No desktop session is needed. Use only for authorized accounts where the times and work-from-home declaration are accurate. Disable the desktop timer before scheduling the same account.

Each Sunday through Thursday, each user gets an independent random check-in minute from 07:30 through 08:59 and check-out minute from 18:00 through 19:59. Times stay fixed across restarts. Preview today (or Sunday on the weekend) without logging in.

```sh
.venv/bin/python meckano_clock.py preview
```

To enable real punches, add the line from [meckano.cron](meckano.cron) to the running user's `crontab -e` and ensure cron is running with `sudo systemctl enable --now cron`. Remove that line to stop. Check `schedule.log` in the clone for results.

Cron runs `schedule` for all listed users every minute during the scheduled hours. Use `schedule --user alice` to restrict it to one account. Overlapping runs are skipped. Missed or failed attempts can run again within the same window. Check-out requires a check-in recorded locally that day. Review missed windows in Meckano.

## Mac schedule

Run `schedule` at login and every calendar minute with launchd. Missed calendar events coalesce on wake. The Mac checks in from the chosen start until the chosen end. After that it only closes an open shift. An overdue check-out takes priority even on a later day or weekend. The next run can then check in for the new workday. Meckano records the actual punch time, so review overnight hours after a late check-out.

## Desktop schedule

For the Linux desktop timer use systemd with X11 or GNOME Wayland and install `libglib2.0-bin libnotify-bin xprintidle`.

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

Use Google Chrome and install requirements in the virtual environment. The existing launch agent runs the same tick command. When .env is missing or has no `MECKANO_USERS` on macOS, the original mkano Keychain entry and existing state still work. Linux always requires .env.
