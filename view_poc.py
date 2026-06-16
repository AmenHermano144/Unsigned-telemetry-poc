from __future__ import annotations

import argparse
import itertools
import random
import re
import string
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import List, Tuple

import requests
from requests.adapters import HTTPAdapter


HOST = "api19.tiktokv.com"
ENDPOINT = f"https://{HOST}/aweme/v1/aweme/stats"
TIMEOUT = 5
DEFAULT_WORKERS = 500
DEFAULT_SESSIONS = 16
DEVICE_POOL_SIZE = 5000

BUILDS = [247, 312, 322, 357, 358, 415, 422, 444, 466]
VID_REGEX = re.compile(r"(?:/video/|v=)(\d{10,30})")
NUMERIC_ID = re.compile(r"^\d{10,30}$")

ANDROID_MODELS: List[Tuple[str, str]] = [
    ("SM-F926B", "samsung"), ("SM-G998B", "samsung"), ("SM-G991B", "samsung"),
    ("SM-A536B", "samsung"), ("SM-A546B", "samsung"), ("SM-S918B", "samsung"),
    ("SM-G781B", "samsung"),
    ("Pixel 7", "google"), ("Pixel 6", "google"), ("Pixel 8", "google"),
    ("Pixel 8 Pro", "google"), ("Pixel 7a", "google"),
    ("Redmi Note 12", "xiaomi"), ("Redmi Note 11", "xiaomi"),
    ("Redmi Note 13", "xiaomi"), ("POCO F5", "xiaomi"), ("POCO F6", "xiaomi"),
    ("POCO X5", "xiaomi"),
    ("OnePlus 11", "oneplus"), ("OnePlus 10", "oneplus"),
    ("OnePlus 12", "oneplus"), ("OnePlus 9", "oneplus"),
    ("OPPO Find X5", "oppo"), ("OPPO Find X6", "oppo"), ("OPPO Reno 8", "oppo"),
    ("vivo X80", "vivo"), ("vivo X90", "vivo"), ("vivo Y78", "vivo"),
    ("Honor 70", "honor"), ("Honor 90", "honor"), ("Honor Magic5", "honor"),
    ("Nothing Phone (2)", "nothing"), ("Nothing Phone (1)", "nothing"),
    ("Realme GT 2", "realme"), ("Realme 11", "realme"),
    ("Motorola Edge 40", "motorola"), ("Motorola Razr 40", "motorola"),
    ("Sony Xperia 1 V", "sony"), ("Sony Xperia 5 V", "sony"),
    ("Nokia X30", "nokia"), ("Nokia G60", "nokia"),
]

IOS_MODELS: List[Tuple[str, str]] = [
    ("iPhone14,5", "apple"), ("iPhone14,2", "apple"), ("iPhone14,3", "apple"),
    ("iPhone14,4", "apple"), ("iPhone14,6", "apple"), ("iPhone14,7", "apple"),
    ("iPhone14,8", "apple"),
]

LAPTOP_MODELS: List[Tuple[str, str]] = [
    ("MacBookPro18,1", "apple"), ("MacBookAir10,1", "apple"),
    ("XPS-15-9520", "dell"), ("ThinkPad-X1-Carbon-Gen10", "lenovo"),
    ("Surface-Laptop-5", "microsoft"), ("HP-Spectre-x360", "hp"),
]

REGIONS = [
    "US", "CA", "GB", "DE", "FR", "IT", "ES", "NL", "SE", "NO",
    "IN", "JP", "KR", "SG", "TH", "ID", "MY", "PH", "VN", "TW",
    "BR", "AR", "MX", "CO", "PE", "CL",
    "AU", "NZ", "RU", "TR", "UA",
]

ANDROID_OS = ["10", "11", "12", "13", "14"]
IOS_OS = ["14.8", "15.6", "16.2", "17.0"]
DESKTOP_OS = ["10", "11", "12"]


def _digits(n: int) -> str:
    return "".join(random.choices(string.digits, k=n))


@dataclass(frozen=True)
class Device:
    did: str
    iid: str
    model: str
    brand: str
    os_version: str
    channel: str
    user_agent: str
    region: str

    @classmethod
    def random(cls) -> "Device":
        kind = random.randint(0, 2)
        if kind == 0:
            model, brand = random.choice(ANDROID_MODELS)
            osv = random.choice(ANDROID_OS)
            ua = (
                f"com.ss.android.ugc.trill/300804 "
                f"(Linux; U; Android {osv}; en_US; {model}; "
                f"Build/RP1A.200720.012; Cronet/58.0.2991.0)"
            )
            channel = "googleplay"
        elif kind == 1:
            model, brand = random.choice(IOS_MODELS)
            osv = random.choice(IOS_OS)
            ua = f"Trill/300804 (iOS {osv})"
            channel = "appstore"
        else:
            model, brand = random.choice(LAPTOP_MODELS)
            osv = random.choice(DESKTOP_OS)
            ua = f"Mozilla/5.0 ({brand}; OS {osv})"
            channel = "desktop"

        return cls(
            did=_digits(19),
            iid=_digits(19),
            model=model,
            brand=brand,
            os_version=osv,
            channel=channel,
            user_agent=ua,
            region=random.choice(REGIONS),
        )


class DevicePool:
    def __init__(self, size: int = DEVICE_POOL_SIZE):
        self._devices: List[Device] = [Device.random() for _ in range(size)]
        self._counter = itertools.count()

    def next(self) -> Device:
        return self._devices[next(self._counter) % len(self._devices)]


class Stats:
    __slots__ = ("sent", "failed", "timeouts", "errors", "_lock")

    def __init__(self) -> None:
        self.sent = 0
        self.failed = 0
        self.timeouts = 0
        self.errors = 0
        self._lock = threading.Lock()

    def hit(self, key: str) -> None:
        with self._lock:
            setattr(self, key, getattr(self, key) + 1)


class ViewSender:
    def __init__(self, pool: DevicePool, sessions: int = DEFAULT_SESSIONS):
        self._pool = pool
        self._sessions = self._build_sessions(sessions)
        self._cycle = itertools.cycle(self._sessions)
        self._cycle_lock = threading.Lock()

    @staticmethod
    def _build_sessions(n: int) -> List[requests.Session]:
        out: List[requests.Session] = []
        for _ in range(n):
            s = requests.Session()
            ad = HTTPAdapter(pool_connections=200, pool_maxsize=200, max_retries=0)
            s.mount("https://", ad)
            s.mount("http://", ad)
            out.append(s)
        return out

    def _session(self) -> requests.Session:
        with self._cycle_lock:
            return next(self._cycle)

    def send(self, video_id: str, stats: Stats) -> None:
        dev = self._pool.next()
        build = random.choice(BUILDS)
        osv = str(random.randint(5, 11))

        params = {
            "app_language": "fr",
            "iid": dev.iid,
            "device_id": dev.did,
            "channel": dev.channel,
            "device_type": dev.model,
            "ac": "wifi",
            "os_version": osv,
            "version_code": str(build),
            "app_name": "trill",
            "device_brand": dev.brand,
            "ssmix": "a",
            "device_platform": "android",
            "aid": "1180",
            "as": "a1iosdfgh",
            "cp": "androide1",
        }
        body = {
            "manifest_version_code": str(build),
            "update_version_code": f"{build}0",
            "play_delta": "1",
            "item_id": video_id,
            "version_code": str(build),
            "aweme_type": "0",
        }
        headers = {
            "Host": HOST,
            "Connection": "keep-alive",
            "Accept-Encoding": "gzip",
            "X-SS-REQ-TICKET": str(int(time.time() * 1000)),
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            "User-Agent": dev.user_agent,
        }

        try:
            r = self._session().post(
                ENDPOINT,
                params=params,
                data=body,
                headers=headers,
                timeout=TIMEOUT,
            )
        except requests.Timeout:
            stats.hit("timeouts")
            return
        except requests.RequestException:
            stats.hit("errors")
            return

        if r.status_code == 200 and "charset=utf-8" in r.headers.get("Content-Type", ""):
            stats.hit("sent")
        else:
            stats.hit("failed")


def resolve_video_id(text: str) -> str:
    text = text.strip()
    if NUMERIC_ID.fullmatch(text):
        return text
    if "tiktok.com/" not in text:
        raise ValueError("not a tiktok link or numeric id")
    r = requests.get(text, timeout=10, allow_redirects=True)
    m = VID_REGEX.search(r.url)
    if not m:
        raise ValueError("couldn't extract video id from final url")
    return m.group(1)


def run(video_id: str, target: int, workers: int = DEFAULT_WORKERS) -> int:
    pool = DevicePool()
    sender = ViewSender(pool)
    stats = Stats()
    stop = threading.Event()
    start = time.monotonic()

    def reporter() -> None:
        while not stop.is_set():
            elapsed = time.monotonic() - start
            rate = stats.sent / elapsed if elapsed > 0 else 0.0
            pct = min(100.0, stats.sent / target * 100 if target else 0)
            sys.stdout.write(
                f"\r  views: {stats.sent}/{target} ({pct:.0f}%)  rate: {rate:.0f}/s  "
            )
            sys.stdout.flush()
            time.sleep(0.25)

    rep = threading.Thread(target=reporter, daemon=True)
    rep.start()

    def worker() -> None:
        while stats.sent < target:
            sender.send(video_id, stats)

    try:
        with ThreadPoolExecutor(max_workers=workers) as ex:
            futs = [ex.submit(worker) for _ in range(workers)]
            for f in futs:
                f.result()
    finally:
        stop.set()
        rep.join(timeout=1)

    elapsed = time.monotonic() - start
    rate = stats.sent / elapsed if elapsed > 0 else 0.0
    pct = min(100.0, stats.sent / target * 100 if target else 0)
    print(f"\r  views: {stats.sent}/{target} ({pct:.0f}%)  rate: {rate:.0f}/s   ")
    return stats.sent


def cli() -> int:
    p = argparse.ArgumentParser(
        prog="view_poc",
        description="TikTok view-count PoC. Authorized testing only.",
    )
    p.add_argument("target", help="TikTok URL or numeric video id")
    p.add_argument("amount", type=int, help="how many views to attempt")
    p.add_argument(
        "-w", "--workers",
        type=int, default=DEFAULT_WORKERS,
        help=f"worker thread count (default {DEFAULT_WORKERS})",
    )
    args = p.parse_args()

    try:
        vid = resolve_video_id(args.target)
    except Exception as e:
        print(f"  [!] {e}", file=sys.stderr)
        return 2

    print(f"  [+] resolved video id: {vid}")
    print(f"  [*] sending {args.amount} views with {args.workers} workers")

    try:
        sent = run(vid, args.amount, args.workers)
    except KeyboardInterrupt:
        print("\n  [!] interrupted")
        return 130

    print(f"  [+] done - {sent} views accepted")
    return 0


if __name__ == "__main__":
    raise SystemExit(cli())
