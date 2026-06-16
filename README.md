# view_poc

Audit PoC

---

## Structure

`view_poc.py` is a single file, separated by layers each with one clear responsibility:

| Layer | Responsibility |
|---|---|
| Constants and tables | Endpoint, builds, device models, regions, OS per platform |
| `Device` (frozen dataclass) | Immutable synthetic identity (did/iid/model/brand/UA/region) |
| `DevicePool` | Precomputed pool of N devices, round-robin delivery without a lock (`itertools.count`) |
| `Stats` | Counters with `threading.Lock` for sent / failed / timeouts / errors |
| `ViewSender` | Builds the POST and fires it at `/aweme/v1/aweme/stats`, with a reusable `requests.Session` pool |
| `resolve_video_id` | Flattens tiktok.com shortlinks by following redirects and extracts the id with a regex |
| `run` | Orchestrator: `ThreadPoolExecutor` with N workers + daemon reporter thread |
| `cli` | Entry point with `argparse` |

---

## Usage

```
pip install requests
python view_poc.py "https://www.tiktok.com/@user/video/72xxxxxxxxxxxxxxxxx" 5000
python view_poc.py 72xxxxxxxxxxxxxxxxx 5000 -w 800
```

If you pass a shortlink (`vm.tiktok.com/...`) it follows the redirects and extracts the id from the final path.

---

## Why it works

The `POST https://api19.tiktokv.com/aweme/v1/aweme/stats?...` endpoint is TikTok's mobile app telemetry sink: the app calls it when a video is played, shared, etc. It's the raw ingestion path for views.

What's broken about it, point by point:

1. **No user authentication.** The endpoint does not require a `sessionid` or any account token. Any client can issue the POST without being logged into any TikTok account.

2. **Request identity is client-supplied.** The only identifiers in flight are `device_id` and `iid` (install id). They're numeric strings generated locally by the app at install time. Replicating them is trivial: 19 random digits are enough, there's no server-side challenge-response that validates the device actually exists.

3. **No cryptographic signing on this path.** Modern TikTok endpoints require signed headers (`X-Gorgon`, `X-Khronos`, `X-Argus`, `X-Ladon`, `msToken`) computed with keys embedded in native libs (`libsscronet.so`, `libmetasec_ml.so`) that take serious reverse engineering to reproduce. The legacy path `/aweme/v1/aweme/stats` with old Trill client builds (`version_code` 247–466, `aid=1180` = TikTok Lite/Trill) accepts requests without those headers or with an obsolete version of the signing scheme. It's an endpoint that survived the hardening pass over the rest of the API.

4. **The count is based on a client-supplied delta.** The body carries `play_delta=1` and the server adds it directly to the video's counter (`item_id`). There's no verification that the client requested the video manifest, did any actual streaming, or that the delta is plausible for the session.

5. **Weak per-device throttling.** Since you can mint a new device per request (or reuse one from a pool of thousands), any per-device rate-limit is bypassed trivially. The only real choke point would be per-IP, sidestepped with proxies; this PoC doesn't even need them at moderate volumes.

"Success" is detected because the server responds `200 OK` with a `Content-Type` that includes `charset=utf-8`. Rate-limit or device-banned responses change one of the two.

---

## Why it's an easy-to-exploit vulnerability

- **Public surface.** It lives on a publicly reachable API (`api19.tiktokv.com`); no internal pivot or stolen credentials required.
- **No secret material.** For the legacy version (`aid=1180`) you don't have to extract keys from a native binary or implement Gorgon/Ladon. The payload is just plain form-encoded data.
- **No state between requests.** Each POST is independent: no handshake, no cookie, no OAuth flow. A `curl` with the right headers is worth as much as any bot worker.
- **Cost per view ≈ 0.** A modest thread pool saturates the local bandwidth before the server starts dropping requests. The original Go with 3000 goroutines hits thousands of views/s from a single host; the Python port with 500 threads lands in the same order of magnitude.
- **Reproducible.** The whole payload is ~15 known parameters. All the "evasion" logic boils down to varying device_id, build, model, and UA within finite tables.

### Impact

- Inflates public metrics (views, shares) → manipulates the recommendation algorithm and "trending" ranking.
- Distorts creator-fund monetization signals.
- Enables astroturfing, competitive sabotage (boosting your own content or a competitor's to make their metrics look artificial), and artificial boosting of paid campaigns.
- Corrupts analytics that third parties (brands, agencies) buy as source-of-truth engagement data.

### Expected mitigations

- Migrate `/aweme/v1/aweme/stats` so it requires the modern signed headers (Gorgon/Khronos/Argus/Ladon + msToken), computed with rotating keys tied to a server-issued install token.
- Bind view ingestion to authenticated sessions or, at minimum, to a short-TTL install token validated server-side before accepting the delta.
- Per-IP / per-device-fingerprint anomaly detection: distribution of UAs, builds, and regions per IP; per-video increment velocity; temporal correlation between manifest request and stat request.
- Delta plausibility checks: the `device_id` must have requested the video's manifest beforehand, and the delta must be consistent with the time since the last request.

---

## Disclaimer

This code exists exclusively for security testing on infrastructure.

Do not use against accounts, videos, or infrastructure you don't own without authorization. Inflating views on real accounts violates TikTok's TOS and, depending on jurisdiction, may fall under computer fraud or unfair competition laws.
"# Unsigned-telemetry-poc" 
