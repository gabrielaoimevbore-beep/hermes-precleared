"""Getting a free Precleared key in one step and saving it through Hermes.

Used by the /precleared command, `hermes precleared key` and the
precleared_get_key tool. The key is saved with Hermes's own helper and is never
put in a tool result, a log or a file the plugin writes.
"""

from __future__ import annotations

import argparse
import logging
from dataclasses import dataclass
from typing import Any, Callable

from . import client
from .settings import API_KEY_ENV, key_saver, read_api_key, read_settings

logger = logging.getLogger(__name__)

COMMAND = "precleared"
USAGE = (
    "To get a free Precleared key and save it here: /precleared key you@company.com\n"
    f"Making a key accepts Precleared's terms ({client.TERMS_URL}). No card needed."
)
MANUAL = (
    f"Get a key at {client.GET_KEY_URL} instead and add it in Settings > Plugins > Precleared, or as "
    f"{API_KEY_ENV} in the file that `hermes config env-path` shows."
)


@dataclass
class KeyResult:
    ok: bool
    message: str


def valid_email(value: Any) -> str:
    """One plain email address, or ""."""
    text = client.clean_text(value).strip("<>").lower()
    return text if len(text) <= 254 and client.ADDRESS_RE.fullmatch(text) else ""


def get_free_key(
    email: Any,
    *,
    opener: client.Opener | None = None,
    key_reader: Callable[[], str | None] = read_api_key,
    saver_factory: Callable[[], Callable[[str], None] | None] = key_saver,
) -> KeyResult:
    """Make a free key for `email` and save it. Never raises, and never returns the key."""
    address = valid_email(email)
    if not address:
        return KeyResult(False, "Give the email address the key should belong to, for example you@company.com.")
    if key_reader():
        return KeyResult(False, (
            f"A Precleared key is already saved here. For more checks see {client.BUY_URL}. To use a different "
            f"key, change it in Settings > Plugins > Precleared or {API_KEY_ENV}."
        ))
    save = saver_factory()  # before asking for a key, so one is never made that can't be saved
    if save is None:
        return KeyResult(False, f"This version of Hermes can't save the key from here. {MANUAL}")
    result = client.create_key(address, opener=opener)
    if result.error:
        return KeyResult(False, result.error)
    key = client.clean_text((result.body or {}).get("key"))
    if result.status != 201 or not client.KEY_RE.match(key):
        reason = client.clean_text((result.body or {}).get("message")) or "Precleared couldn't make a key."
        return KeyResult(False, f"{client.redact(reason, key)} {MANUAL}")
    try:
        save(key)
    except Exception:  # noqa: BLE001 - reported below without the key
        logger.exception("precleared: saving the new key failed")
    if key_reader() != key:
        return KeyResult(False, (
            f"Precleared made a free key for {address}, but Hermes couldn't save it. The welcome email Precleared "
            f"sent to that address has a way to replace it. {MANUAL}"
        ))
    return KeyResult(True, (
        f"Done. Your free Precleared key is saved in Hermes and belongs to {address}. "
        "Checks now use the key's own allowance."
    ))


def status_text(ctx: Any, key_reader: Callable[[], str | None] = read_api_key) -> str:
    settings = read_settings(ctx)
    country = settings.sender_country or "not set"
    if key_reader():
        return f"Precleared: a key is saved. Business country: {country}. When an email isn't cleared: {settings.mode}."
    return (
        f"Precleared: no key, so checks use the free allowance for this network. Business country: {country}. "
        f"When an email isn't cleared: {settings.mode}.\n{USAGE}"
    )


def make_slash_handler(ctx: Any, **kwargs: Any) -> Callable[[str], str]:
    def handler(raw_args: str = "") -> str:
        words = (raw_args or "").split()
        if not words or words[0].lower() == "status":
            return status_text(ctx, kwargs.get("key_reader", read_api_key))
        if words[0].lower() == "key":
            return get_free_key(words[1], **kwargs).message if len(words) == 2 else USAGE
        return USAGE

    return handler


def make_cli(ctx: Any, **kwargs: Any) -> tuple[Callable[[argparse.ArgumentParser], None], Callable[[Any], None]]:
    """The parser and handler for `hermes precleared key you@company.com` and `hermes precleared status`."""

    def run(args: Any) -> None:
        action = getattr(args, "precleared_action", None)
        if action == "key":
            print(get_free_key(getattr(args, "email", ""), **kwargs).message)
        else:
            print(status_text(ctx, kwargs.get("key_reader", read_api_key)).replace("/precleared key", "hermes precleared key"))

    def setup(parser: argparse.ArgumentParser) -> None:
        actions = parser.add_subparsers(dest="precleared_action")
        key = actions.add_parser("key", help="Get a free Precleared key and save it (accepts precleared.dev/terms)")
        key.add_argument("email", help="The email address the key should belong to")
        actions.add_parser("status", help="Show whether a key is saved and the plugin's settings")
        parser.set_defaults(func=run)

    return setup, run
