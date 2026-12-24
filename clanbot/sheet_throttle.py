"""Buffer for Google Sheets requests. Google allows about 60 reads and 60
writes per minute; every request of the bot waits in line here so it stays under that, and a "too many
requests" or server error is retried for up to ~10 minutes instead of failing."""
import logging
import threading
import time
from collections import deque
from http import HTTPStatus

import requests
from gspread.exceptions import APIError
from gspread.http_client import HTTPClient

log = logging.getLogger("clanbot.sheets")

REQUESTS_PER_MINUTE = 50       # stays below Google's 60, leaves room for other tools on the same account
RETRY_WAITS = [15, 30, 60, 60, 60, 60, 60, 60, 60, 60]  # seconds; ~10 minutes in total

_lock = threading.Lock()
_sent: deque[float] = deque()  # times of the requests in the last minute (shared by all threads)


def _wait_for_a_free_slot():
    """Wait until fewer than REQUESTS_PER_MINUTE requests were sent in the last 60 seconds, then claim a slot."""
    # the lock: several sheet requests can run at the same time (each in its own thread)
    while True:
        with _lock:
            now = time.monotonic()
            while _sent and now - _sent[0] > 60:
                _sent.popleft()
            if len(_sent) < REQUESTS_PER_MINUTE:
                _sent.append(now)
                return
            wait = 60 - (now - _sent[0]) + 0.1
        log.info("Sheet requests buffered: waiting %.0f s for Google's per-minute limit", wait)
        time.sleep(wait)


class ThrottledHTTPClient(HTTPClient):
    """gspread's connection to Google, with the waiting line and retries added (used by sheets.Sheet)."""

    def request(self, *args, **kwargs):
        """Every sheet read or write goes through here: wait for a slot, send, and on "too many requests" or a
        Google server error wait and try again; any other error (or the last retry) is passed on."""
        for attempt, wait in enumerate([0] + RETRY_WAITS):
            if wait:
                time.sleep(wait)
            _wait_for_a_free_slot()
            try:
                return super().request(*args, **kwargs)
            except APIError as err:
                retry = err.code == HTTPStatus.TOO_MANY_REQUESTS or err.code >= HTTPStatus.INTERNAL_SERVER_ERROR
                if not retry or attempt == len(RETRY_WAITS):
                    raise
                log.warning("Google Sheets answered %s; retrying in %s s", err.code, RETRY_WAITS[attempt])
            except (requests.ConnectionError, requests.Timeout) as err:  # the network had a hiccup
                if attempt == len(RETRY_WAITS):
                    raise
                log.warning("Google Sheets not reachable (%s); retrying in %s s", type(err).__name__,
                            RETRY_WAITS[attempt])
