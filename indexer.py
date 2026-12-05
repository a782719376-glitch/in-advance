import json, os, re, time, urllib.request

GRAPHQL_URL = "https://api.github.com/graphql"
SEED_CACHE_URL = "https://raw.githubusercontent.com/a782719376-glitch/Wow-/main/data/apps_cache.json"
OUT_DIR = "data"
CHUNKS_DIR = os.path.join(OUT_DIR, "chunks")
SEARCH_DIR = os.path.join(OUT_DIR, "search")
STATE_FILE = os.path.join(OUT_DIR, "state.json")
CACHE_FILE = os.path.join(OUT_DIR, "apps_cache.json")
MANIFEST_FILE = os.path.join(OUT_DIR, "manifest.json")

TARGET_APPS = 100000
CHUNK_SIZE = 100
MAX_REQUESTS = 780
MAX_SECONDS = 1080  # 18 دقيقة بأمان قبل مهلة 25 دقيقة

TOPICS = (
    "topic:android", "topic:android-app", "topic:android-application",
    "topic:fdroid", "topic:apk", "topic:foss", "topic:open-source-android",
    "topic:android-tool", "topic:android-tools", "topic:android-utility",
    "topic:android-client", "topic:android-tv", "topic:android-library",
    "topic:adblock", "topic:adblocker", "topic:adguard",
    "topic:magisk", "topic:magisk-module", "topic:lsposed", "topic:xposed",
    "topic:root", "topic:shizuku", "topic:kernelsu", "topic:revanced", "topic:newpipe",
    "topic:youtube", "topic:youtube-downloader", "topic:downloader",
    "topic:iptv", "topic:vpn", "topic:dns", "topic:privacy", "topic:proxy",
    "topic:launcher", "topic:browser", "topic:file-manager", "topic:gallery",
    "topic:music-player", "topic:video-player", "topic:emulator", "topic:game",
    "topic:jetpack-compose", "topic:kotlin-android", "topic:flutter-app",
    "topic:react-native-app", "topic:xamarin-android", "topic:maui"
)

QUERIES = []
# 1) مواضيع الأندرويد والأدوات المتخصصة
for base in TOPICS:
    for stars in ("stars:>300", "stars:50..300", "stars:10..49", "stars:2..9", "stars:0..1"):
        QUERIES.append(f"{base} {stars} sort:stars-desc")

# 2) لغات البرمجة الخاصة بالأندرويد مقسمة حسب النجوم
for lang in ("language:Kotlin android", "language:Java android", "language:Dart flutter", "language:C++ android"):
    for stars in ("stars:>500", "stars:100..500", "stars:30..99", "stars:10..29", "stars:3..9", "stars:1..2"):
        QUERIES.append(f"{lang} {stars} sort:stars-desc")

# 3) تقسيم ربعي بالسنوات (2016-2026) لتجاوز حد 1000 نتيجة والوصول إلى 100 ألف
QUARTERS = []
for y in range(2026, 2015, -1):
    QUARTERS.extend([
        f"created:{y}-10-01..{y}-12-31",
        f"created:{y}-07-01..{y}-09-30",
        f"created:{y}-04-01..{y}-06-30",
        f"created:{y}-01-01..{y}-03-31",
    ])

for q_date in QUARTERS:
    QUERIES.append(f"topic:android {q_date} sort:stars-desc")
    QUERIES.append(f"apk in:name,description {q_date} sort:stars-desc")
    QUERIES.append(f"language:Kotlin android {q_date} sort:stars-desc")
    QUERIES.append(f"language:Java android {q_date} sort:stars-desc")

# 4) استعلامات مباشرة لأهم الأدوات
for kw in (
    'adblock OR "ad blocker" OR adblocker android',
    'magisk OR lsposed OR xposed OR kernelsu android',
    'dns OR vpn OR proxy android apk',
    'downloader OR player OR iptv android apk',
    'launcher OR keyboard OR "file manager" OR browser android apk',
):
    QUERIES.append(f"{kw} sort:stars-desc")

GQL = """
query($q: String!, $cursor: String) {
  search(query: $q, type: REPOSITORY, first: 50, after: $cursor) {
    pageInfo { hasNextPage endCursor }
    nodes {
      ... on Repository {
        nameWithOwner name description url createdAt updatedAt stargazerCount
        usesCustomOpenGraphImage openGraphImageUrl
        licenseInfo { spdxId }
        owner { login avatarUrl }
        repositoryTopics(first: 5) { nodes { topic { name } } }
        releases(first: 8, orderBy: {field: CREATED_AT, direction: DESC}) {
          nodes {
            tagName publishedAt isPrerelease
            releaseAssets(first: 8) {
              nodes { name downloadUrl size }
            }
          }
        }
      }
    }
  }
}
"""

def fmt_size(b, lang="ar"):
    b = int(b or 0)
    if b <= 0:
        return "—"
    mb = b / (1024 * 1024)
    if mb >= 1:
        v = round(mb, 1)
        return f"{v} MB" if lang == "en" else f"{v} م.ب"
    kb = max(1, round(b / 1024))
    return f"{kb} KB" if lang == "en" else f"{kb} ك.ب"

def calc_rating(stars):
    if stars >= 1000:
        return 5.0
    if stars >= 250:
        return 4.8
    if stars >= 50:
        return 4.6
    if stars >= 10:
        return 4.4
    return 4.2

def load_seed_apps():
    try:
        req = urllib.request.Request(
            SEED_CACHE_URL,
            headers={"User-Agent": "SivanStoreIndexer/5.0"},
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            items = json.loads(resp.read().decode("utf-8"))
            if isinstance(items, list):
                print(f"Imported {len(items)} existing apps from Wow-.")
                return {x["id"]: x for x in items if isinstance(x, dict) and x.get("id")}
    except Exception as e:
        print(f"Seed skipped: {e}")
    return {}

def run_graphql(token, q, cursor=None, retries=3):
    payload = json.dumps({"query": GQL, "variables": {"q": q, "cursor": cursor}}).encode("utf-8")
    for attempt in range(retries):
        try:
            req = urllib.request.Request(
                GRAPHQL_URL, data=payload, method="POST",
                headers={
                    "Content-Type": "application/json",
                    "User-Agent": "SivanStoreIndexer/5.0",
                    "Authorization": f"Bearer {token}",
                },
            )
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception:
            if attempt == retries - 1:
                raise
            time.sleep(2 * (attempt + 1))

def collect_apk_versions(releases):
    def score_asset(a):
        n = (a.get("name") or "").lower()
        if not n.endswith(".apk") or not a.get("downloadUrl"):
            return -1
        s = 10
        if "universal" in n or "arm64" in n:
            s += 3
        if "release" in n:
            s += 2
        if "debug" in n or "unsigned" in n:
            s -= 5
        return s

    versions = []
    best_rel, best_asset = None, None
    for rel in releases or []:
        apks = [(score_asset(a), a) for a in (rel.get("releaseAssets") or {}).get("nodes") or []]
        apks = [x for x in apks if x[0] >= 0]
        if not apks:
            continue
        apks.sort(key=lambda x: x[0], reverse=True)
        top_asset = apks[0][1]
        sz = int(top_asset.get("size") or 0)
        versions.append({
            "version": rel.get("tagName") or "1.0",
            "date": (rel.get("publishedAt") or "")[:10],
            "pre": bool(rel.get("isPrerelease")),
            "size": fmt_size(sz, "ar"),
            "sizeMB": round(max(0.1, sz / (1024 * 1024)), 1) if sz else 10,
            "apkUrl": top_asset["downloadUrl"],
        })
        if best_rel is None and not rel.get("isPrerelease"):
            best_rel, best_asset = rel, top_asset

    if best_rel is None and versions:
        for rel in releases or []:
            apks = [(score_asset(a), a) for a in (rel.get("releaseAssets") or {}).get("nodes") or []]
            apks = [x for x in apks if x[0] >= 0]
            if apks:
                apks.sort(key=lambda x: x[0], reverse=True)
                best_rel, best_asset = rel, apks[0][1]
                break

    return best_rel, best_asset, versions

def organize_and_save(all_apps, state):
    # ترتيب ذكي: الأعلى نجوماً ثم الأحدث ثم أبجدياً من الألف إلى الياء
    apps_list = sorted(
        all_apps.values(),
        key=lambda x: (-int(x.get("stars") or (int(x.get("dlCount") or 0) // 20)), (x.get("nameEn") or "").lower()),
    )

    with open(CACHE_FILE, "w", encoding="utf-8") as f:
        json.dump(apps_list, f, ensure_ascii=False, separators=(",", ":"))
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)

    chunk_files = []
    for i in range(0, len(apps_list), CHUNK_SIZE):
        cname = f"chunk-{len(chunk_files)+1:05d}.json"
        with open(os.path.join(CHUNKS_DIR, cname), "w", encoding="utf-8") as f:
            json.dump(apps_list[i:i+CHUNK_SIZE], f, ensure_ascii=False, separators=(",", ":"))
        chunk_files.append(f"chunks/{cname}")

    shards = {}
    for app in apps_list:
        clean = re.sub(r"[^a-z0-9_-]", "_", (app.get("nameEn") or "").lower())
        tok = clean[:2] if len(clean) >= 2 else (clean[0] if clean else "_")
        arr = shards.setdefault(tok, [])
        if len(arr) < 300:
            arr.append(app)
    for tok, items in shards.items():
        items.sort(key=lambda x: (x.get("nameEn") or "").lower())
        with open(os.path.join(SEARCH_DIR, f"{tok}.json"), "w", encoding="utf-8") as f:
            json.dump(items, f, ensure_ascii=False, separators=(",", ":"))

    with open(MANIFEST_FILE, "w", encoding="utf-8") as f:
        json.dump({
            "totalApps": len(apps_list),
            "targetApps": TARGET_APPS,
            "chunkSize": CHUNK_SIZE,
            "chunks": chunk_files,
            "searchDir": "search/",
            "searchPrefixLen": 2,
            "hasMore": not state["done"],
            "progress": f"{state['qIdx']}/{len(QUERIES)}",
        }, f, ensure_ascii=False, indent=2)

    print(f"Organized & saved {len(apps_list)} apps in {len(chunk_files)} chunks (done={state['done']}).")

def main():
    start_ts = time.time()
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if not token:
        raise RuntimeError("GITHUB_TOKEN is missing")

    os.makedirs(CHUNKS_DIR, exist_ok=True)
    os.makedirs(SEARCH_DIR, exist_ok=True)

    state = {"qIdx": 0, "cursor": None, "done": False}
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            state = json.load(f)
    if state.get("done"):
        print("Target reached or all queries completed.")
        return

    all_apps = {}
    if os.path.exists(CACHE_FILE):
        with open(CACHE_FILE, "r", encoding="utf-8") as f:
            for item in json.load(f):
                all_apps[item["id"]] = item
    else:
        all_apps = load_seed_apps()

    reqs = 0
    while state["qIdx"] < len(QUERIES) and reqs < MAX_REQUESTS and len(all_apps) < TARGET_APPS:
        if time.time() - start_ts >= MAX_SECONDS:
            print("Reached 18-minute safety limit, organizing and saving...")
            break
        q = QUERIES[state["qIdx"]]
        try:
            res = run_graphql(token, q, state.get("cursor"))
        except Exception as e:
            print(f"Paused safely on error: {e}")
            break
        reqs += 1
        sdata = (res.get("data") or {}).get("search")
        if not sdata:
            print("Rate limit or API notice:", res.get("errors"))
            break

        for repo in sdata.get("nodes") or []:
            if not repo:
                continue
            rel, asset, versions = collect_apk_versions((repo.get("releases") or {}).get("nodes"))
            if not asset:
                continue
            full_name = repo["nameWithOwner"]
            app_id = f"gh__{full_name.replace('/', '_')}"
            sz = int(asset.get("size") or 0)
            stars = int(repo.get("stargazerCount") or 0)
            desc = (repo.get("description") or "").strip()
            lic = ((repo.get("licenseInfo") or {}).get("spdxId") or "").strip()
            shots = [repo["openGraphImageUrl"]] if repo.get("usesCustomOpenGraphImage") and repo.get("openGraphImageUrl") else []
            topics = [t["topic"]["name"] for t in ((repo.get("repositoryTopics") or {}).get("nodes") or []) if t.get("topic")]
            all_apps[app_id] = {
                "id": app_id,
                "name": repo["name"],
                "nameEn": repo["name"],
                "dev": (repo.get("owner") or {}).get("login") or "GitHub",
                "devEn": (repo.get("owner") or {}).get("login") or "GitHub",
                "store": "GitHub Releases",
                "storeEn": "GitHub Releases",
                "desc": desc,
                "descEn": desc,
                "stars": stars,
                "rating": calc_rating(stars),
                "license": lic,
                "repoUrl": repo.get("url") or f"https://github.com/{full_name}",
                "size": fmt_size(sz, "ar"),
                "sizeEn": fmt_size(sz, "en"),
                "sizeMB": round(max(0.1, sz / (1024 * 1024)), 1) if sz else 10,
                "created": (repo.get("createdAt") or "2024-01-01")[:10],
                "updated": (rel.get("publishedAt") or repo.get("updatedAt") or "2024-01-01")[:10],
                "version": rel.get("tagName") or "1.0",
                "versions": versions,
                "pkg": full_name,
                "cats": topics[:5],
                "iconUrl": (repo.get("owner") or {}).get("avatarUrl"),
                "shotUrls": shots,
                "apkUrl": asset["downloadUrl"],
                "dlCount": stars * 20,
            }

        pinfo = sdata.get("pageInfo") or {}
        if pinfo.get("hasNextPage") and pinfo.get("endCursor"):
            state["cursor"] = pinfo["endCursor"]
        else:
            state["qIdx"] += 1
            state["cursor"] = None
        time.sleep(0.15)

    if len(all_apps) >= TARGET_APPS or state["qIdx"] >= len(QUERIES):
        state["done"] = True

    organize_and_save(all_apps, state)

if __name__ == "__main__":
    main()
