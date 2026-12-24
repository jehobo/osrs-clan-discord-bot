from types import SimpleNamespace

import pytest
from gspread.exceptions import APIError
from gspread.http_client import HTTPClient

from clanbot import sheet_throttle as st


def api_error(code):
    response = SimpleNamespace(status_code=code, text="", json=lambda: {"error": {"code": code, "message": "x"}})
    return APIError(response)


@pytest.fixture
def fast(monkeypatch):
    monkeypatch.setattr(st, "RETRY_WAITS", [0.01, 0.01, 0.01])
    monkeypatch.setattr(st.time, "sleep", lambda s: None)
    st._sent.clear()


def client():
    return st.ThrottledHTTPClient.__new__(st.ThrottledHTTPClient)


def test_too_many_requests_is_retried(fast, monkeypatch):
    answers = [api_error(429), api_error(429), "ok"]
    monkeypatch.setattr(HTTPClient, "request", lambda self, *a, **k: (
        (_ for _ in ()).throw(answers.pop(0)) if isinstance(answers[0], APIError) else answers.pop(0)))
    assert client().request("get", "url") == "ok"


def test_other_errors_and_too_many_retries_raise(fast, monkeypatch):
    monkeypatch.setattr(HTTPClient, "request", lambda self, *a, **k: (_ for _ in ()).throw(api_error(403)))
    with pytest.raises(APIError):
        client().request("get", "url")
    monkeypatch.setattr(HTTPClient, "request", lambda self, *a, **k: (_ for _ in ()).throw(api_error(429)))
    with pytest.raises(APIError):
        client().request("get", "url")


def test_requests_wait_in_line_when_the_minute_is_full(monkeypatch):
    st._sent.clear()
    clock = [1000.0]
    waited = []
    monkeypatch.setattr(st.time, "monotonic", lambda: clock[0])

    def sleep(seconds):
        waited.append(seconds)
        clock[0] += seconds
    monkeypatch.setattr(st.time, "sleep", sleep)
    for _ in range(st.REQUESTS_PER_MINUTE):
        st._wait_for_a_free_slot()
    assert waited == []
    st._wait_for_a_free_slot()  # the 51st request in the same minute waits for the oldest one to expire
    assert waited and 59 < waited[0] <= 61
