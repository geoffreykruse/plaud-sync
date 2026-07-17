#!/usr/bin/env python3
"""plaud_sync: export your Plaud recordings' transcripts to Markdown files.

Dependency-free (standard library only). One file; read it end to end.

Security posture (deliberate, see SKILL.md):
- The password is prompted with getpass, held in memory for the login call,
  and never written to disk. This differs from the community toolkit, which
  persists email+password in plaintext for auto re-login.
- The bearer token is NOT cached unless --save-token is passed. With it, the
  token (only the token) is written 0600 to ~/.plaud-sync-token.json and
  reused until expiry. --logout deletes the cache.
- Exactly one network destination family: Plaud's own API hosts. A browser
  User-Agent is sent because Plaud 403s non-browser clients (unofficial API;
  if requests start failing with 403/401, Plaud changed something; diff
  against the reference implementation at sergivalverde/plaud-toolkit).

Usage:
  python3 plaud_sync.py sync [folder] [--limit N] [--save-token] [--email E] [--region us|eu]
  python3 plaud_sync.py list [--email E] [--region us|eu] [--save-token]
  python3 plaud_sync.py logout
  python3 plaud_sync.py selftest

Default sync folder: ./transcripts (pass a folder argument to override).
"""
import base64
import getpass
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

BASE_URLS = {"us": "https://api.plaud.ai", "eu": "https://api-euc1.plaud.ai"}
USER_AGENT = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
              "AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/124.0.0.0 Safari/537.36")
TOKEN_CACHE = os.path.join(os.path.expanduser("~"), ".plaud-sync-token.json")
DEFAULT_FOLDER = os.path.join(os.getcwd(), "transcripts")


def http(url, method="GET", headers=None, body=None):
    req = urllib.request.Request(url, data=body, method=method)
    req.add_header("User-Agent", USER_AGENT)
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=60) as res:
            return res.status, json.loads(res.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:200]
        raise SystemExit(f"HTTP {e.code} from {url}: {detail}\n"
                         f"(403/401 can mean Plaud changed its API defenses; "
                         f"diff against sergivalverde/plaud-toolkit.)")
    except urllib.error.URLError as e:
        if "CERTIFICATE_VERIFY_FAILED" in str(e):
            raise SystemExit(
                "TLS certificate verification failed. On macOS with a\n"
                "python.org Python install, run the certificate installer that\n"
                "ships with it, then retry:\n"
                '  open "/Applications/Python 3.XX/Install Certificates.command"\n'
                "(replace 3.XX with your version), or use the system Python:\n"
                "  /usr/bin/python3 plaud_sync.py ...")
        raise SystemExit(f"network error reaching {url}: {e.reason}")


def jwt_expiry(token):
    try:
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        return json.loads(base64.urlsafe_b64decode(payload)).get("exp", 0)
    except Exception:
        return 0


def load_cached_token():
    try:
        with open(TOKEN_CACHE, encoding="utf-8") as f:
            data = json.load(f)
        if data.get("expires_at", 0) > time.time() + 3600:
            return data["access_token"], data.get("region", "us")
    except (OSError, ValueError, KeyError):
        pass
    return None, None


def save_token(token, region):
    data = {"access_token": token, "region": region,
            "expires_at": jwt_expiry(token)}
    fd = os.open(TOKEN_CACHE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f)
    days = max(0, int((jwt_expiry(token) - time.time()) / 86400))
    print(f"token cached at {TOKEN_CACHE} (0600, ~{days} days; "
          f"`plaud_sync.py logout` deletes it)")


def login(email, region):
    if not email:
        email = input("Plaud email: ").strip()
    password = getpass.getpass("Plaud password (not stored): ")
    body = urllib.parse.urlencode({"username": email, "password": password}
                                  ).encode("utf-8")
    del password
    _, data = http(f"{BASE_URLS[region]}/auth/access-token", method="POST",
                   headers={"Content-Type": "application/x-www-form-urlencoded"},
                   body=body)
    if data.get("status") != 0 or not data.get("access_token"):
        raise SystemExit(f"login failed: {data.get('msg') or data}")
    print("login ok")
    return data["access_token"]


def api(token, region, path):
    _, data = http(BASE_URLS[region] + path,
                   headers={"Authorization": f"Bearer {token}",
                            "Content-Type": "application/json"})
    # Region mismatch: Plaud answers -302 with the right domain
    if isinstance(data, dict) and data.get("status") == -302:
        domain = (data.get("data") or {}).get("domains", {}).get("api", "")
        other = "eu" if "euc1" in domain else "us"
        print(f"(account lives in region {other}; switching)")
        return api(token, other, path)
    return data


def list_recordings(token, region):
    data = api(token, region, "/file/simple/web")
    recs = data.get("data_file_list") or data.get("data") or []
    return [r for r in recs if not r.get("is_trash")]


def get_transcript(token, region, rec_id):
    data = api(token, region, f"/file/detail/{rec_id}")
    raw = data.get("data") or data
    transcript = ""
    for item in raw.get("pre_download_content_list") or []:
        content = item.get("data_content") or ""
        if len(content) > len(transcript):
            transcript = content
    return raw, transcript


def slugify(name):
    return re.sub(r"[^A-Za-z0-9]+", "_", name or "").strip("_")[:50]


def record_markdown(rec, transcript):
    date = time.strftime("%Y-%m-%d", time.localtime(rec.get("start_time", 0) / 1000))
    title = rec.get("filename") or rec.get("file_name") or rec.get("id", "recording")
    minutes = round(rec.get("duration", 0) / 60000)
    body = [
        "---",
        f"plaud_id: {rec.get('id') or rec.get('file_id')}",
        f'title: "{title}"',
        f"date: {date}",
        f"duration: {minutes}m",
        "source: plaud",
        "processed: false",
        "---",
        "",
        f"# {title}",
        "",
        transcript or "*(No transcript available)*",
        "",
    ]
    fname = f"{date}_{slugify(title) or 'recording'}.md"
    return fname, "\n".join(body)


def get_auth(argv):
    email = arg_value(argv, "--email")
    region = arg_value(argv, "--region") or "us"
    if region not in BASE_URLS:
        raise SystemExit("--region must be us or eu")
    token, cached_region = load_cached_token()
    if token:
        print("using cached token")
        return token, cached_region or region
    token = login(email, region)
    if "--save-token" in argv:
        save_token(token, region)
    return token, region


def arg_value(argv, flag):
    if flag in argv:
        i = argv.index(flag)
        if i + 1 < len(argv):
            return argv[i + 1]
    return None


def cmd_list(argv):
    token, region = get_auth(argv)
    recs = list_recordings(token, region)
    print(f"{len(recs)} recording(s):")
    for r in recs:
        date = time.strftime("%Y-%m-%d", time.localtime(r.get("start_time", 0) / 1000))
        flag = "T" if r.get("is_trans") else "-"
        print(f"  {date}  [{flag}]  {r.get('filename')}  ({r.get('id')})")
    print("([T] = transcript available)")


def cmd_sync(argv):
    positional = [a for a in argv if not a.startswith("--")
                  and a != arg_value(argv, "--email")
                  and a != arg_value(argv, "--region")
                  and a != arg_value(argv, "--limit")]
    folder = positional[0] if positional else DEFAULT_FOLDER
    limit = int(arg_value(argv, "--limit") or 0)
    token, region = get_auth(argv)
    recs = list_recordings(token, region)
    print(f"found {len(recs)} recording(s); syncing to {folder}")
    os.makedirs(folder, exist_ok=True)
    synced = skipped = empty = 0
    for rec in recs:
        rec_id = rec.get("id") or rec.get("file_id")
        date = time.strftime("%Y-%m-%d", time.localtime(rec.get("start_time", 0) / 1000))
        probe = os.path.join(folder, f"{date}_{slugify(rec.get('filename')) or 'recording'}.md")
        if os.path.exists(probe):
            skipped += 1
            continue
        raw, transcript = get_transcript(token, region, rec_id)
        rec = {**rec, **{k: v for k, v in raw.items() if k in ("file_name",)}}
        fname, content = record_markdown(rec, transcript)
        with open(os.path.join(folder, fname), "w", encoding="utf-8") as f:
            f.write(content)
        if not transcript:
            empty += 1
        synced += 1
        print(f"  synced {fname}" + ("" if transcript else "  (no transcript)"))
        if limit and synced >= limit:
            print(f"(stopping at --limit {limit})")
            break
    print(f"done: {synced} synced, {skipped} already present, "
          f"{empty} without transcripts")


def cmd_logout(_argv):
    if os.path.exists(TOKEN_CACHE):
        os.remove(TOKEN_CACHE)
        print(f"deleted {TOKEN_CACHE}")
    else:
        print("no cached token")


def cmd_selftest(_argv):
    assert slugify("2026-07-13 Chris Risner call!") == "2026_07_13_Chris_Risner_call"
    assert slugify("") == ""
    fake = base64.urlsafe_b64encode(json.dumps({"exp": 123}).encode()).decode().rstrip("=")
    assert jwt_expiry(f"x.{fake}.y") == 123
    assert jwt_expiry("garbage") == 0
    rec = {"id": "abc", "filename": "Team sync", "start_time": 1770000000000,
           "duration": 1800000}
    fname, content = record_markdown(rec, "hello world")
    assert fname.endswith("_Team_sync.md") and "plaud_id: abc" in content
    assert "duration: 30m" in content and "processed: false" in content
    fname2, content2 = record_markdown(rec, "")
    assert "*(No transcript available)*" in content2
    print("selftest ok")


def main():
    cmds = {"sync": cmd_sync, "list": cmd_list, "logout": cmd_logout,
            "selftest": cmd_selftest}
    if len(sys.argv) < 2 or sys.argv[1] not in cmds:
        print(__doc__.strip())
        sys.exit(2)
    cmds[sys.argv[1]](sys.argv[2:])


if __name__ == "__main__":
    main()
