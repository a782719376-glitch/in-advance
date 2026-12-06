import concurrent.futures, json, os, re, shutil, time, urllib.request

OUT_DIR = "data"
CHUNKS_DIR = os.path.join(OUT_DIR, "chunks")
SEARCH_DIR = os.path.join(OUT_DIR, "search")
MANIFEST_FILE = os.path.join(OUT_DIR, "manifest.json")
LOCAL_CACHE = os.path.join(OUT_DIR, "apps_cache.json")

CHUNK_SIZE = 100
WORKERS = 120  # سرعة قصوى: يفحص أكثر من 10,000 تطبيق في الدقيقة

SUSPICIOUS_WORDS = {
    "malware", "trojan", "spyware", "ransomware", "keylogger", "stealer",
    "backdoor", "botnet", "rat", "payload", "exploit", "phishing", "ddos",
    "bruteforce", "grabber", "token-grabber", "sms-bomber", "otp-bypass",
    "carding", "virus", "adware", "crypter", "binder", "crack", "cracked",
    "keygen", "pirate", "pirated", "warez", "mod-apk", "modapk",
    "unlocked-pro", "free-coins", "cheat-engine", "hack-tool", "hacking-tool",
    "metasploit", "msfvenom", "meterpreter", "cobalt", "reverse-shell",
    "revshell", "bind-shell", "ransom", "locker", "worm", "rootkit",
    "dropper", "spynote", "ahmyth", "craxsrat", "dendroid", "androrat",
    "fake-app", "phish", "scam", "dump-sms", "hidden-camera", "stealth-spy",
    "frp-bypass", "bypass-frp", "account-stealer", "card-skimmer",
}

IMPERSONATED_BRANDS = (
    "whatsapp", "instagram", "snapchat", "tiktok", "facebook", "messenger",
    "pubg", "free fire", "freefire", "roblox", "minecraft", "netflix",
    "spotify", "paypal", "binance", "coinbase", "google play", "play store",
    "truecaller", "chatgpt", "onlyfans",
)

BAD_APK_PATTERNS = ("debug.apk", "unsigned.apk", "-test.apk", "payload.apk", "trojan.apk", "rat.apk")

def load_source_apps():
    if os.path.exists(LOCAL_CACHE):
        with open(LOCAL_CACHE, "r", encoding="utf-8") as f:
            return json.load(f)
    items = []
    if os.path.exists(MANIFEST_FILE):
        with open(MANIFEST_FILE, "r", encoding="utf-8") as f:
            man = json.load(f)
        for ch in man.get("chunks") or []:
            p = os.path.join(OUT_DIR, ch)
            if os.path.exists(p):
                with open(p, "r", encoding="utf-8") as cf:
                    part = json.load(cf)
                    if isinstance(part, list):
                        items.extend(part)
    return items

def local_security_pass(app):
    name = (app.get("nameEn") or app.get("name") or "").strip()
    desc = (app.get("descEn") or app.get("desc") or "").strip()
    cats = [str(c).lower() for c in (app.get("cats") or [])]
    apk_url = (app.get("apkUrl") or "").strip()
    store = (app.get("storeEn") or app.get("store") or "").lower()
    stars = int(app.get("stars") or (int(app.get("dlCount") or 0) // 20))

    if not name or not apk_url.lower().startswith("https://"):
        return False, "invalid_url"
    low_apk = apk_url.lower()
    if not low_apk.endswith(".apk") or any(low_apk.endswith(b) for b in BAD_APK_PATTERNS):
        return False, "bad_apk_type"

    full_text = f"{name} {desc} {' '.join(cats)} {app.get('pkg','')}".lower()
    words = set(re.findall(r"[a-z0-9_-]+", full_text))
    if words & SUSPICIOUS_WORDS:
        return False, "malware_or_hack_keywords"

    is_fdroid = "github" not in store
    if not is_fdroid and stars < 100:
        low_name = name.lower()
        for brand in IMPERSONATED_BRANDS:
            if brand in low_name and "client" not in full_text and "wrapper" not in full_text and "foss" not in full_text:
                return False, "brand_impersonation"

    clean_vers = []
    for v in (app.get("versions") or []):
        vu = (v.get("apkUrl") or "").strip()
        if vu.lower().startswith("https://") and vu.lower().endswith(".apk") and not any(vu.lower().endswith(b) for b in BAD_APK_PATTERNS):
            clean_vers.append(v)
    app["versions"] = clean_vers
    app["trustBadge"] = "Verified Repo" if is_fdroid else ("GitHub Popular" if stars >= 20 else "GitHub Direct")
    return True, "ok"

def network_apk_check(app):
    apk_url = app["apkUrl"]
    try:
        req_head = urllib.request.Request(
            apk_url,
            headers={"User-Agent": "SivanFastVerifier/4.0", "Range": "bytes=0-511"},
        )
        with urllib.request.urlopen(req_head, timeout=5) as resp:
            if getattr(resp, "status", 200) not in (200, 206):
                return None, "http_error"
            head = resp.read(512)
            if not head.startswith(b"PK\x03\x04"):
                return None, "not_valid_apk_binary"
            cr = resp.headers.get("Content-Range") or ""
            total_sz = 0
            if "/" in cr and cr.split("/")[-1].isdigit():
                total_sz = int(cr.split("/")[-1])
            elif (resp.headers.get("Content-Length") or "").isdigit():
                total_sz = int(resp.headers.get("Content-Length"))
            if total_sz and total_sz < 30 * 1024:
                return None, "too_small_fake"

        req_tail = urllib.request.Request(
            apk_url,
            headers={"User-Agent": "SivanFastVerifier/4.0", "Range": "bytes=-65536"},
        )
        with urllib.request.urlopen(req_tail, timeout=5) as resp_t:
            tail = resp_t.read(65536)
            if b"AndroidManifest.xml" not in tail:
                return None, "missing_android_manifest"
    except Exception:
        return None, "dead_or_unreachable_link"

    app["verified"] = True
    return app, "clean"

def main():
    t0 = time.time()
    os.makedirs(OUT_DIR, exist_ok=True)
    raw_apps = load_source_apps()
    total_before = len(raw_apps)

    seen_ids = set()
    candidates = []
    stats = {}
    for app in raw_apps:
        aid = app.get("id")
        if not aid or aid in seen_ids:
            stats["duplicate_removed"] = stats.get("duplicate_removed", 0) + 1
            continue
        seen_ids.add(aid)
        ok, reason = local_security_pass(app)
        if ok:
            candidates.append(app)
        else:
            stats[reason] = stats.get(reason, 0) + 1

    print(f"Local filter: {total_before} -> {len(candidates)} candidates. Checking APK signatures & links with {WORKERS} threads...")

    clean_apps = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=WORKERS) as pool:
        for res_app, reason in pool.map(network_apk_check, candidates):
            if res_app:
                clean_apps.append(res_app)
            else:
                stats[reason] = stats.get(reason, 0) + 1

    clean_apps.sort(
        key=lambda x: (
            -(1 if x.get("shotUrls") else 0),
            -int(x.get("stars") or (int(x.get("dlCount") or 0) // 20)),
            (x.get("nameEn") or "").lower(),
        )
    )

    shutil.rmtree(CHUNKS_DIR, ignore_errors=True)
    shutil.rmtree(SEARCH_DIR, ignore_errors=True)
    os.makedirs(CHUNKS_DIR, exist_ok=True)
    os.makedirs(SEARCH_DIR, exist_ok=True)

    chunk_files = []
    for i in range(0, len(clean_apps), CHUNK_SIZE):
        cname = f"chunk-{len(chunk_files)+1:05d}.json"
        with open(os.path.join(CHUNKS_DIR, cname), "w", encoding="utf-8") as f:
            json.dump(clean_apps[i:i+CHUNK_SIZE], f, ensure_ascii=False, separators=(",", ":"))
        chunk_files.append(f"chunks/{cname}")

    shards = {}
    for app in clean_apps:
        text = f"{app.get('nameEn','')} {app.get('name','')} {app.get('descEn','')} {app.get('desc','')} {' '.join(app.get('cats') or [])}"
        tokens = set()
        for w in re.findall(r"[a-z0-9\u0600-\u06ff]{2,}", text.lower()):
            tokens.add(w[:2])
        if not tokens:
            tokens.add("_")
        for tok in list(tokens)[:8]:
            arr = shards.setdefault(tok, [])
            if len(arr) < 350:
                arr.append(app)

    for tok, items in shards.items():
        with open(os.path.join(SEARCH_DIR, f"{tok}.json"), "w", encoding="utf-8") as f:
            json.dump(items, f, ensure_ascii=False, separators=(",", ":"))

    cache_bytes = json.dumps(clean_apps, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(cache_bytes) < 90 * 1024 * 1024:
        with open(LOCAL_CACHE, "wb") as f:
            f.write(cache_bytes)

    total_vers = sum(max(1, len(a.get("versions") or [])) for a in clean_apps)
    with open(MANIFEST_FILE, "w", encoding="utf-8") as f:
        json.dump({
            "totalApps": len(clean_apps),
            "totalVersions": total_vers,
            "scannedTotal": total_before,
            "removedCount": total_before - len(clean_apps),
            "removalBreakdown": stats,
            "chunkSize": CHUNK_SIZE,
            "chunks": chunk_files,
            "searchDir": "search/",
            "searchPrefixLen": 2,
            "searchFields": ["name", "desc", "cats"],
            "verifiedClean": True,
            "elapsedSeconds": round(time.time() - t0, 1),
            "hasMore": False,
        }, f, ensure_ascii=False, indent=2)

    print(f"DONE in {round(time.time()-t0,1)}s! {total_before} -> {len(clean_apps)} clean apps | {total_vers} APK versions.")

if __name__ == "__main__":
    main()
