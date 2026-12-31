"""Read private account settings without exporting them to child processes."""
from dataclasses import dataclass, field
import os
from pathlib import Path
import pwd
import re
import sys

from dotenv import dotenv_values

ENV = Path(__file__).resolve().with_name(".env")


@dataclass(frozen=True)
class Account:
    name: str
    email: str = field(repr=False)
    password: str = field(repr=False)


def desktop_user():
    return pwd.getpwuid(os.getuid()).pw_name


def accounts(path=ENV):
    if not path.exists():
        if sys.platform == 'darwin':
            # Keep the original Mac agent working without copying its password.
            return {desktop_user(): None}
        raise SystemExit("Create .env from .env.example first.")
    info = path.stat()
    if info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise SystemExit("Use a private .env owned by this user with chmod 600.")
    values = dotenv_values(path, interpolate=False)
    names = (values.get('MECKANO_USERS') or '').split(',')
    result = {}
    emails = set()
    for raw in names:
        name = raw.strip()
        if not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]*', name) or name in result:
            raise SystemExit("Check MECKANO_USERS for invalid or duplicate names.")
        email = (values.get(name + '_EMAIL') or '').strip()
        password = values.get(name + '_PASSWORD')
        if not email or not password or password == 'replace-me' or email.casefold() in emails:
            raise SystemExit(f"Check credentials for {name} and remove duplicate emails.")
        emails.add(email.casefold())
        result[name] = Account(name, email, password)
    return result
