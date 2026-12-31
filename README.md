# Meckano clock

A macOS Playwright script for checking attendance and clocking in. When Meckano requests a work-from-home declaration, the script checks it automatically. Only use this where that declaration is accurate. Clock-out is manual.

## Setup

Install Google Chrome and Python 3. Run in zsh from the project directory.

```zsh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

If the login is missing from macOS Keychain, save it once. Enter the password at the prompt.

```zsh
read "MKANO_USER?Meckano email: "
security add-generic-password -s mkano -a "$MKANO_USER" -U -w
```

## Commands

- `.venv/bin/python meckano_clock.py status` reads the current clock state.
- `.venv/bin/python meckano_clock.py in` clocks in immediately if currently out.
- `.venv/bin/python meckano_clock.py tick` runs one scheduled check. It can create a real attendance entry.
- `.venv/bin/python -m unittest` runs local tests without accessing Meckano.

## Scheduling

The local launch agent `com.sagy.meckano-clock` runs `tick` every 300 seconds and on load. On a new Mac, create a user LaunchAgent with the absolute paths to the virtual environment's Python and the script, followed by `tick`. The machine-specific plist lives outside the repository.

On Sunday through Thursday, the script checks for an unlocked Mac with activity in the last five minutes. The daily window opens between 08:23 and 08:40 and closes between 19:20 and 19:40 local time. A local marker and the dashboard's recent reports prevent repeat scheduled clock-ins. State and logs live in `~/.local/state/meckano-clock`.
