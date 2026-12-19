"""Container entry point for the provider, standalone or as a Home Assistant OS add-on.

As an add-on, Supervisor writes the options to /data/options.json. The integration sets
them when it manages the add-on. The APNs key is read from the add-on's config folder
(/config) when the operator placed it there, otherwise from the private key store in
/data/apns, which the integration fills through the provider's authenticated upload.
Standalone, the environment described in provider.env.example is used as is.

Secrets are read while the process still runs as root, then it drops to an unprivileged
user before it accepts connections.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

OPTIONS_FILE = Path("/data/options.json")
CONFIG_DIR = Path("/config")
TOKEN_FILE = Path("/data/service_token")
KEY_STORE = Path("/data/apns")
KEY_STORE_FILE = "AuthKey.p8"
SERVICE_UID = 10001
MIN_TOKEN_LENGTH = 32

_TEN_ALNUM = re.compile(r"^[A-Z0-9]{10}$")
_BUNDLE = re.compile(r"^[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+$")
_KEY_FILE = re.compile(r"^[A-Za-z0-9._-]+\.p8$")


class OptionsError(ValueError):
    """The add-on options cannot start the provider. The message never contains a secret."""


def environment_from_options(options: dict, *, config_dir: Path = CONFIG_DIR,
                             token_file: Path = TOKEN_FILE, key_store: Path = KEY_STORE) -> dict[str, str]:
    """Validate the add-on options and return the provider environment.

    The service token is written to ``token_file`` (mode 0600) so the provider reads it
    as a secret file instead of from the environment. ``key_store`` holds an uploaded
    APNs key; a key file in the config folder takes precedence over it.
    """
    environment = options.get("apns_environment")
    if environment not in ("development", "production"):
        raise OptionsError("apns_environment must be development or production")
    transport = options.get("transport")
    if transport not in ("fixture", "apns"):
        raise OptionsError("transport must be fixture or apns")
    bundle_id = str(options.get("apns_bundle_id", "")).strip()
    if not _BUNDLE.match(bundle_id):
        raise OptionsError("apns_bundle_id must be the app's bundle identifier")
    token = str(options.get("service_token", ""))
    if len(token) < MIN_TOKEN_LENGTH or token != token.strip():
        raise OptionsError(f"service_token must be at least {MIN_TOKEN_LENGTH} characters without spaces at the ends")
    port = options.get("port", 8443)
    if not isinstance(port, int) or not 1024 <= port <= 65535:
        raise OptionsError("port must be between 1024 and 65535")
    rate = options.get("rate_per_minute", 120)
    if not isinstance(rate, int) or not 10 <= rate <= 1000:
        raise OptionsError("rate_per_minute must be between 10 and 1000")

    env = {
        "APNS_ENVIRONMENT": environment,
        "APNS_TRANSPORT": transport,
        "APNS_BUNDLE_ID": bundle_id,
        "HLA_LISTEN_HOST": "127.0.0.1",
        "HLA_LISTEN_PORT": str(port),
        "HLA_ALLOW_PLAINTEXT_LOOPBACK": "1",
        "HLA_RATE_PER_MINUTE": str(rate),
        "HLA_SERVICE_TOKEN_FILE": str(token_file),
        "HLA_KEY_STORE_DIR": str(key_store),
    }
    if transport == "apns":
        team_id = str(options.get("apns_team_id", "")).strip()
        key_id = str(options.get("apns_key_id", "")).strip()
        key_file = str(options.get("apns_key_file", "")).strip()
        if not _TEN_ALNUM.match(team_id):
            raise OptionsError("apns_team_id must be the 10-character Team ID")
        if not _TEN_ALNUM.match(key_id):
            raise OptionsError("apns_key_id must be the 10-character Key ID")
        if not _KEY_FILE.match(key_file):
            raise OptionsError("apns_key_file must be a .p8 file name in the add-on config folder")
        key_path = config_dir / key_file
        if not key_path.is_file():
            key_path = key_store / KEY_STORE_FILE
        if not key_path.is_file():
            raise OptionsError(f"{key_file} was not found in the add-on config folder, and no key was uploaded "
                               "from the integration")
        env.update(APNS_TEAM_ID=team_id, APNS_KEY_ID=key_id, APNS_PRIVATE_KEY_FILE=str(key_path))

    token_file.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(token_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w") as handle:
        handle.write(token)
    os.chmod(token_file, 0o600)
    return env


def prepare_key_store(key_store: Path = KEY_STORE, uid: int = SERVICE_UID, *, ops=os) -> None:
    """Create the private key store, owned by the service user so it can save an uploaded key."""
    key_store.mkdir(mode=0o700, parents=True, exist_ok=True)
    if ops.geteuid() == 0:
        ops.chown(key_store, uid, uid)
        for item in key_store.iterdir():
            ops.chown(item, uid, uid)
    os.chmod(key_store, 0o700)


def drop_privileges(uid: int = SERVICE_UID, *, ops=os) -> bool:
    """Switch to ``uid`` when running as root. Returns whether it switched."""
    if ops.geteuid() != 0:
        return False
    ops.setgroups([])
    ops.setgid(uid)
    ops.setuid(uid)
    if ops.geteuid() == 0:  # pragma: no cover - defensive
        raise SystemExit("could not drop root privileges")
    return True


def main() -> None:
    import logging

    from aiohttp import web

    from . import server

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    if OPTIONS_FILE.exists():
        try:
            options = json.loads(OPTIONS_FILE.read_text())
            os.environ.update(environment_from_options(options))
            prepare_key_store()
        except (OptionsError, json.JSONDecodeError) as error:
            raise SystemExit(f"Invalid add-on options: {error}") from None
    app, host, port, context = server.from_environment()  # Reads every secret file.
    drop_privileges()
    web.run_app(app, host=host, port=port, ssl_context=context, access_log=None)


if __name__ == "__main__":
    main()
