import random
import re
import threading
import time

import httpx

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"

client = httpx.Client(
    timeout=httpx.Timeout(45.0, connect=10.0),
    headers={"User-Agent": UA, "Accept": "application/json, text/html;q=0.9, */*;q=0.8"},
    follow_redirects=True,
    limits=httpx.Limits(max_connections=32, max_keepalive_connections=32),
)


class Pacer:
    """Spaces out Workday requests: a minimum gap per server (wd1, wd3, ...) and across all of them.
    A 429 pauses that server and doubles its gap; a run of successes slowly narrows it again."""
    BASE = 1.0       # seconds between requests to one server
    OVERALL = 0.5    # seconds between any two Workday requests
    SLOWEST = 2.0

    def __init__(self):
        self.lock = threading.Lock()
        self.gap, self.ready, self.streak = {}, {}, {}
        self.overall_ready = 0.0
        self.stats = {}  # server -> [requests, 429s, first_request_time, last_response_time]

    def wait(self, server):
        while True:
            with self.lock:
                now = time.monotonic()
                at = max(self.ready.get(server, 0.0), self.overall_ready)
                if at <= now:
                    self.ready[server] = now + self.gap.get(server, self.BASE)
                    self.overall_ready = now + self.OVERALL
                    s = self.stats.setdefault(server, [0, 0, now, now])
                    s[0] += 1
                    return
            time.sleep(min(at - now, 1.0))  # re-check: a 429 elsewhere may have moved the slot

    def ok(self, server):
        with self.lock:
            self.stats[server][3] = time.monotonic()
            self.streak[server] = self.streak.get(server, 0) + 1
            if self.streak[server] >= 20:
                self.gap[server] = max(self.BASE, self.gap.get(server, self.BASE) * 0.8)
                self.streak[server] = 0

    def throttled(self, server, pause):
        with self.lock:
            now = time.monotonic()
            self.stats[server][1] += 1
            self.stats[server][3] = now
            self.streak[server] = 0
            self.gap[server] = min(self.SLOWEST, self.gap.get(server, self.BASE) * 2)
            self.ready[server] = max(self.ready.get(server, 0.0), now + pause)

    def summary(self):
        return [f"workday {s}: {n} requests, {hits} rate-limited, {last - first:.0f}s"
                for s, (n, hits, first, last) in sorted(self.stats.items())]


pacer = Pacer()
_WORKDAY = re.compile(r"https://[^/]+\.(wd\d+)\.myworkdayjobs\.com/")


def _retry_after(r):
    try:
        return float(r.headers.get("retry-after", 0))
    except ValueError:  # HTTP-date form
        return 0.0


def _req(method, url, tries=None, **kw):
    """Retry timeouts / 5xx once and rate limits (429) a few times — transient blips shouldn't fail a source.
    Workday's 429s come from Cloudflare and tend to last for the whole run, so give up on those sooner."""
    m = _WORKDAY.match(url)
    server = m.group(1) if m else None
    tries = tries or (3 if server else 4)
    for attempt in range(tries):
        if server:
            pacer.wait(server)
        try:
            r = client.request(method, url, **kw)
            if r.status_code == 429:
                backoff = 3 * 3 ** attempt if server else 10 * 2 ** attempt
                pause = min(_retry_after(r) or backoff, 60) + random.uniform(0, 3)
                # the server header + body tell a real rate limit apart from a bot-protection challenge page
                print(f"429 from {httpx.URL(url).host} {method} (server={r.headers.get('server')}, "
                      f"retry-after={r.headers.get('retry-after')})", flush=True)
                if server:
                    pacer.throttled(server, pause)
                if attempt < tries - 1:
                    if not server:
                        time.sleep(pause)
                    continue
            if r.status_code in (500, 502, 503, 504) and attempt == 0 and tries > 1:
                time.sleep(3)
                continue
            r.raise_for_status()
            if server:
                pacer.ok(server)
            return r
        except (httpx.TimeoutException, httpx.TransportError):
            if attempt or tries == 1:
                raise
            time.sleep(3)


def get_json(url, **kw):
    return _req("GET", url, **kw).json()


def post_json(url, body, **kw):
    return _req("POST", url, json=body, **kw).json()


def get_text(url, **kw):
    return _req("GET", url, **kw).text
