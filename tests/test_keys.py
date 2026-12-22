import argparse
import json

import pytest

from conftest import FakeCtx, FakeOpener, keys, tools

KEY = "pc_live_" + "Ab3" * 10 + "xy"
MADE = {"key": KEY, "key_prefix": KEY[:12], "free_per_day": 25, "terms_url": "https://precleared.dev/terms", "message": "Save it now."}


class Store:
    """Hermes's saved secret: read it, save it, or refuse to save."""

    def __init__(self, value=None, fail=False, missing=False):
        self.value, self.fail, self.missing = value, fail, missing

    def read(self):
        return self.value

    def saver(self):
        return None if self.missing else self.save

    def save(self, key):
        if self.fail:
            raise OSError("disk full: " + key)
        self.value = key


def run(email, store, answer=lambda body, request: (201, MADE)):
    opener = FakeOpener(answer)
    return keys.get_free_key(email, opener=opener, key_reader=store.read, saver_factory=store.saver), opener


def test_a_key_is_made_and_saved_in_one_step():
    store = Store()
    result, opener = run(" Sam@Acme.co.uk ", store)
    assert result.ok and store.value == KEY
    assert "sam@acme.co.uk" in result.message and KEY not in result.message
    request = opener.requests[0]
    assert request["url"] == "https://precleared.dev/api/v1/keys" and request["method"] == "POST"
    assert request["body"] == {"email": "sam@acme.co.uk", "use_case": "Hermes: cold-email check before each send"}
    assert "authorization" not in request["headers"] and request["headers"]["user-agent"].startswith("hermes-precleared/")


@pytest.mark.parametrize("email", ["", None, "sam", "sam@acme", "a@b.co, c@d.co", "sam@acme.co.uk now", 42])
def test_a_bad_address_makes_nothing(email):
    result, opener = run(email, Store())
    assert not result.ok and opener.requests == []


def test_a_saved_key_is_never_replaced():
    result, opener = run("sam@acme.co.uk", Store(value="pc_live_old"))
    assert not result.ok and "already saved" in result.message and opener.requests == []
    assert "pc_live_old" not in result.message


def test_nothing_is_made_when_hermes_cannot_save_it():
    result, opener = run("sam@acme.co.uk", Store(missing=True))
    assert not result.ok and opener.requests == [] and "https://precleared.dev/get-key" in result.message


def test_a_failed_save_says_so_without_the_key(caplog):
    result, _ = run("sam@acme.co.uk", Store(fail=True))
    assert not result.ok and "couldn't save it" in result.message
    assert KEY not in result.message


@pytest.mark.parametrize("status,body,words", [
    (429, {"error": "too_many_keys", "message": "This email address already has three keys."}, "already has three keys"),
    (400, {"error": "invalid_request", "message": "Give a valid email address."}, "valid email address"),
    (500, b"oops", "couldn't make a key"),
    (201, {"key": "something else"}, "couldn't make a key"),
])
def test_refusals_are_passed_on(status, body, words):
    store = Store()
    result, _ = run("sam@acme.co.uk", store, lambda b, r: (status, body))
    assert not result.ok and words in result.message and store.value is None


def test_the_tool_never_returns_the_key():
    store, opener = Store(), FakeOpener(lambda b, r: (201, MADE))
    handler = tools.make_get_key_handler(opener=opener, key_reader=store.read, saver_factory=store.saver)
    text = handler({"email": "sam@acme.co.uk"})
    assert json.loads(text)["saved"] is True and KEY not in text and store.value == KEY
    assert "error" in json.loads(handler(None))


def test_the_chat_command():
    store, opener = Store(), FakeOpener(lambda b, r: (201, MADE))
    handler = keys.make_slash_handler(FakeCtx({"sender_country": "US"}), opener=opener, key_reader=store.read, saver_factory=store.saver)
    assert "no key" in handler("") and "Business country: US" in handler("status")
    assert handler("key") == keys.USAGE and handler("help") == keys.USAGE
    assert "https://precleared.dev/terms" in keys.USAGE
    assert handler("key sam@acme.co.uk").startswith("Done.") and store.value == KEY
    assert "a key is saved" in handler("")


def test_the_terminal_command(capsys):
    store, opener = Store(), FakeOpener(lambda b, r: (201, MADE))
    setup, run_cli = keys.make_cli(FakeCtx(), opener=opener, key_reader=store.read, saver_factory=store.saver)
    parser = argparse.ArgumentParser(prog="hermes precleared")
    setup(parser)
    run_cli(parser.parse_args(["status"]))
    status = capsys.readouterr().out
    assert "hermes precleared key you@company.com" in status and "(https://precleared.dev/terms)" in status
    run_cli(parser.parse_args(["key", "sam@acme.co.uk"]))
    out = capsys.readouterr().out
    assert out.startswith("Done.") and KEY not in out and store.value == KEY
    run_cli(parser.parse_args([]))
    assert "a key is saved" in capsys.readouterr().out
