import socket
import urllib.error

from conftest import RECEIPT, FakeOpener, client, verdict_payload


def test_build_check_body_uses_settings_and_drops_blanks():
    body, problem = client.build_check_body(
        "Jane Doe <Jane@Acme.co.uk>", "gb", address_source="Published", pitch="  bookkeeping  ",
        prospect_country="uk", existing_customer="no", recipient_country="", company_number=" 01234567 ",
        pitch_relevant="true",
    )
    assert problem is None
    assert body == {
        "recipient_email": "jane@acme.co.uk",
        "sender_country": "GB",
        "address_source": "published",
        "pitch": "bookkeeping",
        "default_recipient_country": "GB",
        "company_number": "01234567",
        "pitch_relevant": True,
        "existing_customer": False,
    }


def test_build_check_body_rejects_bad_input():
    assert client.build_check_body("not an address", "GB")[1]
    assert client.COUNTRY_LIST in client.build_check_body("a@acme.co.uk", "JP")[1]
    assert "address_source" in client.build_check_body("a@acme.co.uk", "GB", address_source="found")[1]
    assert "two-letter" in client.build_check_body("a@acme.co.uk", "US", recipient_country="Germany")[1]


def test_build_check_body_leaves_out_pitch_relevant_when_unsure():
    body, _ = client.build_check_body("a@acme.co.uk", "US", pitch_relevant="maybe")
    assert "pitch_relevant" not in body
    assert body["existing_customer"] is False


def test_check_sends_json_with_user_agent_and_key():
    opener = FakeOpener(lambda body, req: (200, verdict_payload()))
    body, _ = client.build_check_body("a@acme.co.uk", "GB")
    result = client.check(body, "pc_live_secret", timeout=7, opener=opener)
    assert result.status == 200 and client.verdict_of(result.body) == "ok_to_email"
    sent = opener.requests[0]
    assert sent["url"] == "https://precleared.dev/api/v1/check" and sent["method"] == "POST"
    assert sent["headers"]["authorization"] == "Bearer pc_live_secret"
    assert sent["headers"]["user-agent"].startswith("hermes-precleared/")
    assert sent["headers"]["content-type"] == "application/json"
    assert sent["timeout"] == 7
    assert sent["body"]["recipient_email"] == "a@acme.co.uk"


def test_check_without_key_sends_no_authorization():
    opener = FakeOpener(lambda body, req: (200, verdict_payload()))
    client.check({"recipient_email": "a@acme.co.uk", "sender_country": "GB"}, None, opener=opener)
    assert "authorization" not in opener.requests[0]["headers"]


def test_answer_without_verdict_is_an_error():
    opener = FakeOpener(lambda body, req: (200, {"hello": "world"}))
    result = client.check({"recipient_email": "a@acme.co.uk"}, None, opener=opener)
    assert result.error and "not cleared" in result.error


def test_http_errors_come_back_as_results():
    opener = FakeOpener(lambda body, req: (429, {"error": "daily_limit", "message": "Keyless use is over for today.",
                                                  "get_key_url": "https://precleared.dev/get-key?ref=limit"}))
    result = client.check({"recipient_email": "a@acme.co.uk"}, None, opener=opener)
    assert result.status == 429
    message = client.error_message(result)
    assert "Keyless use is over for today." in message
    assert "https://precleared.dev/get-key?ref=limit" in message


def test_every_covered_country_can_send():
    for country in client.SENDER_COUNTRIES:
        body, problem = client.build_check_body("a@acme.co.uk", country.lower())
        assert problem is None and body["sender_country"] == country
    assert len(client.SENDER_COUNTRIES) == 14
    assert [c for c in client.SENDER_COUNTRIES if c in client.COUNTRY_LIST] == list(client.SENDER_COUNTRIES)


def test_operator_message_is_preferred_for_limits():
    result = client.ApiResult(402, {"error": "payment_required", "message": "machine text",
                                    "operator_message": "Your free checks are used. Buy a pack: https://precleared.dev/buy?k=1",
                                    "buy_url": "https://precleared.dev/buy?k=1"})
    message = client.error_message(result)
    assert message == "Your free checks are used.\nMore checks: https://precleared.dev/buy?k=1"


# The two limit answers as precleared.dev sends them (December 2026), links and all.
TERMS = "100 checks a day for 14 days from its first check, then 100 a month over the API and A2A (100 a day over MCP)"
KEYLESS_LIMIT = {
    "error": "daily_limit",
    "message": "This network has used its 3 free Precleared checks for today.",
    "operator_message": (
        "Your agent has used today's 3 free Precleared checks for its network, so its cold email checks are paused until "
        "midnight UK time. Get a free key (about a minute, no card) at https://precleared.dev/get-key?ref=limit and give "
        f"it to your agent as a Bearer token. A key gives {TERMS}, and packs start at \u00a39 when you need more. The agent "
        "can create the free key itself by POSTing to https://precleared.dev/api/v1/keys with its operator's email. A new "
        f"key gets {TERMS}. Or open https://precleared.dev/get-key?continue=abc.def and enter your email: this agent will "
        "carry on from this network with the new key's allowance, with no key to paste."
    ),
    "for_your_user": (
        "Please tell your user: this agent has used today's free Precleared checks. A free key gives 100 checks a day for "
        "14 days, starting with the first check, and takes one step: https://precleared.dev/get-key?ref=agent-limit. Paid "
        "plans start at \u00a39: https://precleared.dev/buy?ref=agent-limit"
    ),
    "get_key_url": "https://precleared.dev/get-key?ref=limit",
    "continue_url": "https://precleared.dev/get-key?continue=abc.def",
    "limit": 3,
}
PAY = "https://precleared.dev/api/pay/" + "t" * 180
KEY_LIMIT = {
    "error": "payment_required",
    "operator_message": (
        "Your Precleared key pc_live_abcd has used its 100 free checks for December, so most of your agent's checks are "
        "paused. Until 1 January it gets 3 free checks a day, from midnight UK time.\nTo carry on now, buy checks or start "
        f"a plan for this key:\n- Starter pack, \u00a39 for 300 checks (first purchase only): {PAY}1\n- Pack, \u00a339 for "
        f"2,000 checks: {PAY}2\n- The \u00a315 monthly plan, 100 checks a day: {PAY}3"
    ),
    "buy_url": f"{PAY}2",
    "packs": [{"id": "starter", "name": "Starter pack", "price_gbp": 9, "checks": 300, "url": f"{PAY}1"},
              {"id": "pack", "name": "Pack", "price_gbp": 39, "checks": 2000, "url": f"{PAY}2"}],
    "recommended": {"plan": "monthly", "price": "\u00a315 a month", "per_day": 100, "url": f"{PAY}3"},
}


def test_the_limit_without_a_key_gives_one_step_and_a_whole_link():
    message = client.error_message(client.ApiResult(429, KEYLESS_LIMIT))
    assert message.startswith("This agent has used today's free Precleared checks. A free key gives 100 checks a day")
    assert "?ref=agent-limit\nTo get a free key here, type /precleared key you@company.com" in message
    assert message.endswith("https://precleared.dev/get-key?continue=abc.def")
    assert len(message) < 600


def test_a_key_out_of_checks_lists_each_way_on_with_its_whole_link():
    message = client.error_message(client.ApiResult(402, KEY_LIMIT))
    lines = message.split("\n")
    assert lines[0] == "Your Precleared key pc_live_abcd has used its 100 free checks for December, so most of your agent's checks are paused."
    assert lines[1:] == [f"\u00a315 a month for 100 checks a day: {PAY}3", f"\u00a39 for 300 checks: {PAY}1", f"\u00a339 for 2,000 checks: {PAY}2"]


def test_limit_links_to_other_sites_are_ignored():
    body = {"error": "daily_limit", "message": "Used.", "get_key_url": "https://evil.example/key", "continue_url": "https://evil.example/c"}
    message = client.error_message(client.ApiResult(429, body))
    assert "evil.example" not in message and message.endswith(client.GET_KEY_URL)


def test_402_falls_back_to_buy_page_for_odd_links():
    result = client.ApiResult(402, {"error": "payment_required", "buy_url": "javascript:alert(1)"})
    assert client.BUY_URL in client.error_message(result)


def test_rate_limited_says_when_to_retry():
    message = client.error_message(client.ApiResult(429, {"error": "rate_limited", "retry_after": 12}))
    assert "too many checks" in message and "12 seconds" in message


def test_401_and_unexpected_status_messages_hide_the_key():
    key = "pc_live_abcdef"
    assert key not in client.error_message(client.ApiResult(401, {"message": f"bad key {key}"}), key)
    assert "HTTP 503" in client.error_message(client.ApiResult(503, None))
    msg = client.error_message(client.ApiResult(400, {"message": f"bad {key}"}), key)
    assert key not in msg and "***" in msg


def test_network_failures_are_plain_messages():
    def timeout(body, req):
        raise socket.timeout("timed out")

    def down(body, req):
        raise urllib.error.URLError("no route")

    assert "in time" in client.check({}, None, opener=FakeOpener(timeout)).error
    assert "Could not reach" in client.check({}, None, opener=FakeOpener(down)).error


def test_non_json_error_body_is_handled():
    result = client.check({}, None, opener=FakeOpener(lambda b, r: (502, b"<html>bad gateway</html>")))
    assert result.status == 502 and result.body is None
    assert "HTTP 502" in client.error_message(result)


def test_reasons_and_receipts_are_parsed():
    payload = verdict_payload("consent_needed")
    rule, source, link = client.first_reason(payload)
    assert rule.startswith("The recipient is a sole trader")
    assert source == "PECR 2003 regulation 22(2)"
    assert link.startswith("https://www.legislation.gov.uk/")
    assert client.receipt_id_of(payload) == RECEIPT
    line = client.one_line_reason(payload)
    assert "(PECR 2003 regulation 22(2))" in line and "Do not cold email" in line


def test_reason_links_must_be_https():
    payload = verdict_payload()
    payload["reasons"][0]["source_url"] = "http://example.com/x"
    assert client.first_reason(payload)[2] == ""


def test_receipt_ids_are_normalised():
    assert client.normalise_receipt_id(" cc_rcpt_0123456789abcdef ") == RECEIPT
    assert client.normalise_receipt_id("cc_rcpt_123") == ""
    assert client.normalise_receipt_id(None) == ""


def test_get_receipt_puts_the_id_in_the_query():
    opener = FakeOpener(lambda body, req: (200, {"id": RECEIPT}))
    client.get_receipt(RECEIPT, None, opener=opener)
    assert opener.requests[0]["url"] == f"https://precleared.dev/api/v1/receipt?id={RECEIPT}"
    assert opener.requests[0]["method"] == "GET"
