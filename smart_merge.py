import concurrent.futures, json, os, re, shutil, time, urllib.request

OUT_DIR = "data"
CHUNKS_DIR = os.path.join(OUT_DIR, "chunks")
SEARCH_DIR = os.path.join(OUT_DIR, "search")
MANIFEST_FILE = os.path.join(OUT_DIR, "manifest.json")
LOCAL_CACHE = os.path.join(OUT_DIR, "apps_cache.json")

CHUNK_SIZE = 100
MAX_REPOS = 500

CORE_FDROID_REPOS = [
    ("F-Droid", "https://f-droid.org/repo"),
    ("F-Droid Archive", "https://f-droid.org/archive"),
    ("IzzyOnDroid", "https://apt.izzysoft.de/fdroid/repo"),
    ("Guardian Project", "https://guardianproject.info/fdroid/repo"),
    ("Guardian Project Archive", "https://guardianproject.info/fdroid/archive"),
    ("Kali NetHunter", "https://store.nethunter.com/repo"),
]

EXTRA_FDROID_REPOS = [
    ("microG", "https://microg.org/fdroid/repo"),
    ("Bitwarden", "https://mobileapp.bitwarden.com/fdroid/repo"),
    ("Briar Project", "https://briarproject.org/fdroid/repo"),
    ("Gadgetbridge", "https://freeyourgadget.codeberg.page/fdroid/repo"),
    ("Molly", "https://molly.im/fdroid/repo"),
    ("Molly FOSS", "https://molly.im/fdroid/foss/fdroid/repo"),
    ("Session", "https://fdroid.getsession.org/fdroid/repo"),
    ("NewPipe", "https://archive.newpipe.net/fdroid/repo"),
    ("Collabora Office", "https://www.collaboraoffice.com/downloads/fdroid/repo"),
    ("LibRetro", "https://fdroid.libretro.com/repo"),
    ("KDE Android", "https://cdn.kde.org/android/stable-releases/fdroid/repo"),
    ("KDE Android Nightly", "https://cdn.kde.org/android/fdroid/repo"),
    ("Calyx Institute", "https://calyxos.gitlab.io/calyx-fdroid-repo/fdroid/repo"),
    ("DivestOS Official", "https://divestos.org/fdroid/official"),
    ("DivestOS Unofficial", "https://divestos.org/fdroid/unofficial"),
    ("Fedilab Apps", "https://fdroid.fedilab.app/repo"),
    ("Bromite", "https://fdroid.bromite.org/fdroid/repo"),
    ("Netsyms", "https://repo.netsyms.com/fdroid/repo"),
    ("Umbrella", "https://secfirst.org/fdroid/repo"),
    ("Patched Apps", "https://thecapslock.gitlab.io/fdroid-patched-apps/fdroid/repo"),
    ("Wind Offline", "https://guardianproject-wind.s3.amazonaws.com/fdroid/repo"),
    ("PikaSim", "https://pikasim.com/fdroid/repo"),
    ("WG Tunnel", "https://raw.githubusercontent.com/wgtunnel/fdroid/main/fdroid/repo"),
    ("2br-2b", "https://raw.githubusercontent.com/2br-2b/Fdroid-repo/master/fdroid/repo"),
]

LIST_SOURCES_JSON = [
    "https://raw.githubusercontent.com/userkilled/FDroid-List-Repository/main/droidify_repos.json",
]

LIST_SOURCES_TEXT = [
    "https://raw.githubusercontent.com/userkilled/FDroid-List-Repository/main/links.md",
    "https://gist.githubusercontent.com/emtee40/14599261cbb230000bd4af815e15b56b/raw",
]

def fetch_text(url, timeout=22):
    req = urllib.request.Request(url, headers={"User-Agent": "SivanSmartMerger/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="ignore")

def fetch_json(url, timeout=22):
    return json.loads(fetch_text(url, timeout=timeout))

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

def pick_loc(val, prefer="ar"):
    if isinstance(val, str):
        return val.strip()
    if isinstance(val, dict):
        order = ("ar", "ar-SA", "en-US", "en") if prefer == "ar" else ("en-US", "en", "ar", "ar-SA")
        for k in order:
            if isinstance(val.get(k), str) and val[k].strip():
                return val[k].strip()
        for v in val.values():
            if isinstance(v, str) and v.strip():
                return v.strip()
    return ""

def norm_source_key(url):
    if not url:
        return ""
    m = re.search(r"github\.com/([^/]+/[^/]+)", url.lower())
    if m:
        return m.group(1).rstrip("/").removesuffix(".git")
    return ""

def load_local_apps():
    if os.path.exists(LOCAL_CACHE):
        with open(LOCAL_CACHE, "r", encoding="utf-8") as f:
            items = json.load(f)
        print(f"Loaded {len(items)} local apps from {LOCAL_CACHE}")
        return items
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
    print(f"Loaded {len(items)} local apps from chunks")
    return items

def parse_fdroid_modern(store_name, base_url, data):
    base = base_url.rstrip("/")
    pkgs = data.get("packages") or {}
    out = []
    for pkg_id, pdata in pkgs.items():
        if not isinstance(pdata, dict):
            continue
        meta = pdata.get("metadata") or {}
        vers_map = pdata.get("versions") or {}
        if not isinstance(vers_map, dict) or not vers_map:
            continue
        ver_list = []
        for vobj in vers_map.values():
            finfo = vobj.get("file") or {}
            fname = finfo.get("name") or ""
            if not fname.endswith(".apk"):
                continue
            man = vobj.get("manifest") or {}
            uses_sdk = man.get("usesSdk") or {}
            sz = int(finfo.get("size") or 0)
            added_ms = int(vobj.get("added") or meta.get("lastUpdated") or 0)
            dt = time.strftime("%Y-%m-%d", time.gmtime(added_ms / 1000)) if added_ms > 0 else "2024-01-01"
            ver_list.append({
                "version": str(man.get("versionName") or "1.0"),
                "versionCode": int(man.get("versionCode") or 0),
                "targetSdk": int(uses_sdk.get("targetSdkVersion") or 0),
                "date": dt,
                "pre": False,
                "size": fmt_size(sz, "ar"),
                "sizeMB": round(max(0.1, sz / (1024 * 1024)), 1) if sz else 10,
                "apkUrl": f"{base}/{fname.lstrip('/')}",
            })
        if not ver_list:
            continue
        ver_list.sort(key=lambda x: (x.get("versionCode", 0), x.get("date", "")), reverse=True)
        latest = ver_list[0]

        name_ar = pick_loc(meta.get("name"), "ar") or pkg_id
        name_en = pick_loc(meta.get("name"), "en") or name_ar
        desc_ar = pick_loc(meta.get("summary") or meta.get("description"), "ar")
        desc_en = pick_loc(meta.get("summary") or meta.get("description"), "en") or desc_ar
        icon_obj = meta.get("icon") or {}
        icon_path = ""
        if isinstance(icon_obj, dict):
            for loc_val in icon_obj.values():
                if isinstance(loc_val, dict) and loc_val.get("name"):
                    icon_path = loc_val["name"]
                    break
        icon_url = f"{base}/{icon_path.lstrip('/')}" if icon_path else ""

        shots = []
        sc_phone = ((meta.get("screenshots") or {}).get("phone") or {})
        if isinstance(sc_phone, dict):
            for loc_list in sc_phone.values():
                if isinstance(loc_list, list):
                    for s in loc_list[:6]:
                        if isinstance(s, dict) and s.get("name"):
                            shots.append(f"{base}/{s['name'].lstrip('/')}")
                    if shots:
                        break

        src_url = meta.get("sourceCode") or meta.get("webSite") or ""
        added_ms = int(meta.get("added") or 0)
        created = time.strftime("%Y-%m-%d", time.gmtime(added_ms / 1000)) if added_ms > 0 else latest["date"]
        out.append({
            "id": f"fd__{pkg_id}",
            "name": name_ar,
            "nameEn": name_en,
            "dev": meta.get("authorName") or store_name,
            "devEn": meta.get("authorName") or store_name,
            "store": store_name,
            "storeEn": store_name,
            "desc": desc_ar[:400],
            "descEn": desc_en[:400],
            "stars": 0,
            "rating": 4.6,
            "license": meta.get("license") or "",
            "repoUrl": src_url,
            "sourceKey": norm_source_key(src_url),
            "targetSdk": latest.get("targetSdk", 0),
            "modern": latest.get("targetSdk", 0) >= 28 or latest["date"] >= "2022-01-01",
            "size": latest["size"],
            "sizeEn": fmt_size(int(latest["sizeMB"] * 1024 * 1024), "en"),
            "sizeMB": latest["sizeMB"],
            "created": created,
            "updated": latest["date"],
            "version": latest["version"],
            "versions": [{k: v for k, v in x.items() if k not in ("versionCode", "targetSdk")} for x in ver_list[:10]],
            "pkg": pkg_id,
            "cats": (meta.get("categories") or [])[:5],
            "iconUrl": icon_url,
            "shotUrls": shots,
            "apkUrl": latest["apkUrl"],
            "dlCount": 500,
        })
    return out

def parse_fdroid_v1(store_name, base_url, data):
    base = base_url.rstrip("/")
    apps_meta = {a.get("packageName"): a for a in (data.get("apps") or []) if a.get("packageName")}
    pkgs = data.get("packages") or {}
    out = []
    for pkg_id, vers in pkgs.items():
        if not isinstance(vers, list) or not vers:
            continue
        ver_list = []
        for vobj in vers:
            fname = vobj.get("apkName") or ""
            if not fname.endswith(".apk"):
                continue
            sz = int(vobj.get("size") or 0)
            added_ms = int(vobj.get("added") or 0)
            dt = time.strftime("%Y-%m-%d", time.gmtime(added_ms / 1000)) if added_ms > 0 else "2024-01-01"
            ver_list.append({
                "version": str(vobj.get("versionName") or "1.0"),
                "versionCode": int(vobj.get("versionCode") or 0),
                "targetSdk": int(vobj.get("targetSdkVersion") or 0),
                "date": dt,
                "pre": False,
                "size": fmt_size(sz, "ar"),
                "sizeMB": round(max(0.1, sz / (1024 * 1024)), 1) if sz else 10,
                "apkUrl": f"{base}/{fname.lstrip('/')}",
            })
        if not ver_list:
            continue
        ver_list.sort(key=lambda x: (x.get("versionCode", 0), x.get("date", "")), reverse=True)
        latest = ver_list[0]
        meta = apps_meta.get(pkg_id) or {}
        locs = meta.get("localized") or {}
        ar_loc = locs.get("ar") or locs.get("ar-SA") or {}
        en_loc = locs.get("en-US") or locs.get("en") or {}
        name_en = en_loc.get("name") or meta.get("name") or pkg_id
        name_ar = ar_loc.get("name") or name_en
        desc_en = en_loc.get("summary") or meta.get("summary") or en_loc.get("description") or ""
        desc_ar = ar_loc.get("summary") or desc_en
        icon = meta.get("icon") or ""
        icon_url = f"{base}/icons/{icon}" if icon else ""
        src_url = meta.get("sourceCode") or meta.get("webSite") or ""
        out.append({
            "id": f"fd__{pkg_id}",
            "name": name_ar,
            "nameEn": name_en,
            "dev": meta.get("authorName") or store_name,
            "devEn": meta.get("authorName") or store_name,
            "store": store_name,
            "storeEn": store_name,
            "desc": desc_ar[:400],
            "descEn": desc_en[:400],
            "stars": 0,
            "rating": 4.6,
            "license": meta.get("license") or "",
            "repoUrl": src_url,
            "sourceKey": norm_source_key(src_url),
            "targetSdk": latest.get("targetSdk", 0),
            "modern": latest.get("targetSdk", 0) >= 28 or latest["date"] >= "2022-01-01",
            "size": latest["size"],
            "sizeEn": fmt_size(int(latest["sizeMB"] * 1024 * 1024), "en"),
            "sizeMB": latest["sizeMB"],
            "created": latest["date"],
            "updated": latest["date"],
            "version": latest["version"],
            "versions": [{k: v for k, v in x.items() if k not in ("versionCode", "targetSdk")} for x in ver_list[:10]],
            "pkg": pkg_id,
            "cats": (meta.get("categories") or [])[:5],
            "iconUrl": icon_url,
            "shotUrls": [],
            "apkUrl": latest["apkUrl"],
            "dlCount": 500,
        })
    return out

def fetch_latest_fdroid_index(repo_tuple):
    sname, url = repo_tuple
    base = url.rstrip("/")
    for fname in ("index-v3.json", "index-v2.json", "index-v1.json"):
        try:
            data = fetch_json(f"{base}/{fname}", timeout=22)
            if isinstance(data, dict) and "packages" in data:
                if fname == "index-v1.json":
                    return sname, fname, parse_fdroid_v1(sname, base, data)
                return sname, fname, parse_fdroid_modern(sname, base, data)
        except Exception:
            continue
    return sname, None, []

def collect_all_repo_urls():
    repos = list(CORE_FDROID_REPOS) + list(EXTRA_FDROID_REPOS)
    seen_urls = {u.rstrip("/") for _, u in repos}

    for src in LIST_SOURCES_JSON:
        try:
            comm = fetch_json(src, timeout=22)
            for r in (comm if isinstance(comm, list) else []):
                u = (r.get("address") or "").rstrip("/")
                if u.startswith("http") and u not in seen_urls and r.get("enabled", True):
                    repos.append((r.get("name") or "F-Droid Repo", u))
                    seen_urls.add(u)
                if len(repos) >= MAX_REPOS:
                    return repos
        except Exception as e:
            print(f"List JSON skip: {e}")

    for src in LIST_SOURCES_TEXT:
        try:
            txt = fetch_text(src, timeout=22)
            for raw_u in re.findall(r"https?://[^\s\?\"'>]+", txt):
                u = raw_u.rstrip("/")
                if ("fdroid" in u.lower() or u.endswith("/repo")) and u not in seen_urls:
                    repos.append((u.split("//", 1)[-1].split("/")[0], u))
                    seen_urls.add(u)
                if len(repos) >= MAX_REPOS:
                    return repos
        except Exception as e:
            print(f"List text skip: {e}")

    return repos

def merge_records(base, inc):
    if not base.get("shotUrls") and inc.get("shotUrls"):
        base["shotUrls"] = inc["shotUrls"]
    if inc.get("iconUrl") and ("avatars.githubusercontent.com" in (base.get("iconUrl") or "") or not base.get("iconUrl")):
        base["iconUrl"] = inc["iconUrl"]
    if len(inc.get("desc") or "") > len(base.get("desc") or ""):
        base["desc"] = inc["desc"]
    if len(inc.get("descEn") or "") > len(base.get("descEn") or ""):
        base["descEn"] = inc["descEn"]
    if not base.get("license") and inc.get("license"):
        base["license"] = inc["license"]
    if inc.get("targetSdk", 0) > base.get("targetSdk", 0):
        base["targetSdk"] = inc["targetSdk"]
        base["modern"] = inc.get("modern", True)

    seen_v = {v.get("version"): v for v in (base.get("versions") or []) if v.get("version")}
    for v in (inc.get("versions") or []):
        vn = v.get("version")
        if vn and vn not in seen_v:
            seen_v[vn] = v
    base["versions"] = sorted(seen_v.values(), key=lambda x: x.get("date") or "", reverse=True)[:12]

    cats = list(dict.fromkeys((base.get("cats") or []) + (inc.get("cats") or [])))
    base["cats"] = cats[:6]
    base["stars"] = max(int(base.get("stars") or 0), int(inc.get("stars") or 0))
    base["dlCount"] = max(int(base.get("dlCount") or 0), int(inc.get("dlCount") or 0))
    if (inc.get("updated") or "") > (base.get("updated") or ""):
        base["updated"] = inc["updated"]
        if inc.get("apkUrl"):
            base["apkUrl"] = inc["apkUrl"]
            base["version"] = inc.get("version") or base.get("version")
    return base

def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    merged = {}
    key_index = {}

    def add_or_merge(app):
        app = dict(app)
        src_k = app.pop("sourceKey", "") or norm_source_key(app.get("repoUrl") or "")
        pkg_k = (app.get("pkg") or "").lower().strip()
        name_k = f"{(app.get('nameEn') or '').lower().strip()}|{(app.get('devEn') or '').lower().strip()}"

        match_id = None
        for k in (src_k, pkg_k, name_k):
            if k and k in key_index:
                match_id = key_index[k]
                break

        if match_id and match_id in merged:
            merged[match_id] = merge_records(merged[match_id], app)
        else:
            aid = app["id"]
            merged[aid] = app
            for k in (src_k, pkg_k, name_k):
                if k:
                    key_index[k] = aid

    for a in load_local_apps():
        add_or_merge(a)

    repos = collect_all_repo_urls()
    print(f"Scanning {len(repos)} F-Droid repositories in parallel...")
    ok_repos = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
        for sname, used_fmt, apps in pool.map(fetch_latest_fdroid_index, repos):
            if apps:
                ok_repos += 1
                for a in apps:
                    add_or_merge(a)
                print(f"[{ok_repos}] {sname} ({used_fmt}): +{len(apps)} -> unique: {len(merged)}")

    apps_list = sorted(
        merged.values(),
        key=lambda x: (
            -(1 if x.get("modern", True) else 0),
            -(1 if x.get("shotUrls") else 0),
            -int(x.get("stars") or (int(x.get("dlCount") or 0) // 20)),
            (x.get("nameEn") or "").lower(),
        ),
    )

    shutil.rmtree(CHUNKS_DIR, ignore_errors=True)
    shutil.rmtree(SEARCH_DIR, ignore_errors=True)
    os.makedirs(CHUNKS_DIR, exist_ok=True)
    os.makedirs(SEARCH_DIR, exist_ok=True)

    chunk_files = []
    for i in range(0, len(apps_list), CHUNK_SIZE):
        cname = f"chunk-{len(chunk_files)+1:05d}.json"
        with open(os.path.join(CHUNKS_DIR, cname), "w", encoding="utf-8") as f:
            json.dump(apps_list[i:i+CHUNK_SIZE], f, ensure_ascii=False, separators=(",", ":"))
        chunk_files.append(f"chunks/{cname}")

    shards = {}
    for app in apps_list:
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

    cache_bytes = json.dumps(apps_list, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(cache_bytes) < 90 * 1024 * 1024:
        with open(LOCAL_CACHE, "wb") as f:
            f.write(cache_bytes)

    with_shots = sum(1 for a in apps_list if a.get("shotUrls"))
    total_vers = sum(max(1, len(a.get("versions") or [])) for a in apps_list)

    with open(MANIFEST_FILE, "w", encoding="utf-8") as f:
        json.dump({
            "totalApps": len(apps_list),
            "withScreenshots": with_shots,
            "totalVersions": total_vers,
            "chunkSize": CHUNK_SIZE,
            "chunks": chunk_files,
            "searchDir": "search/",
            "searchPrefixLen": 2,
            "searchFields": ["name", "desc", "cats"],
            "reposMerged": ok_repos,
            "hasMore": False,
        }, f, ensure_ascii=False, indent=2)

    print(f"DONE! {ok_repos} repos -> {len(apps_list)} unique apps | {with_shots} with screenshots | {total_vers} APK versions.")

if __name__ == "__main__":
    main()
