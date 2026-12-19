# 안 열리는 카드 그림 고치기 (앱 데이터를 다 만든 뒤, 기준 데이터 비교 전에 돈다).
# TCGPlayer 상품 사진은 상품에 사진이 없으면 403 이 난다. 그런 주소를 데이터에서 빼고 대신 그림을 쓴다.
#   포켓몬 일본판: 포켓몬 카드게임 일본 공식 사이트(pokemon-card.com)에서 같은 카드(세트·번호) 그림
#   디지몬·리프트바운드: 번호가 같은 일반판 카드 그림 (한정판·변형 사진이 없을 때)
#   포켓몬 영문판: 주소만 뺀다 (앱이 다른 그림을 쓴다)
# 열리는 주소는 tool/.cache/img_alive.json 에 남겨 다음부터는 새 주소만 열어 본다.
#
#   python tool/fix_images.py
import io, json, os, re, sys, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_games import ROOT, CACHE, fetch  # noqa: E402

ASSETS = os.path.join(ROOT, "assets")
ALIVE = os.path.join(ROOT, "tool", ".cache", "img_alive.json")
JA_OFFICIAL = os.path.join(ROOT, "tool", ".cache", "ja_official.json")
PCG = "https://www.pokemon-card.com"


def load(p, default):
    try:
        return json.load(io.open(p, encoding="utf-8"))
    except Exception:
        return default


def save(p, v):
    json.dump(v, io.open(p, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))


def status(url):
    req = urllib.request.Request(url, headers={"User-Agent": "card-price-scanner/1.0", "Range": "bytes=0-0"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except Exception:
        return 0


def broken_urls(urls, alive):
    """열어 본 적 없는 주소만 열어 본다. 403·404 만 '없음'으로 (429·접속 실패는 다음에 다시)."""
    todo = sorted({u for u in urls if u and "tcgplayer-cdn" in u and u not in alive})
    with ThreadPoolExecutor(12) as ex:
        res = list(ex.map(status, todo))
    bad = set()
    for u, s in zip(todo, res):
        if s and s < 400:
            alive[u] = 1
        elif s in (403, 404):
            bad.add(u)
    print(f"  거래소 사진 새로 열어 봄 {len(todo)}, 없음 {len(bad)}")
    return bad


def ja_official(cid, name, cache):
    """공식 사이트: 카드 이름으로 찾고, 그림 폴더(세트)와 상세 번호가 맞는 카드 그림."""
    if cid in cache:
        return cache[cid]
    sid, num = cid.rsplit("-", 1)
    url = ""
    try:
        hits = []
        for pg in range(1, 6):  # 이름이 흔하면 여러 쪽
            q = urllib.parse.urlencode({"keyword": name, "regulation_sidebar_form": "all", "sm_and_keyword": "true", "page": pg})
            j = json.loads(fetch(f"{PCG}/card-search/resultAPI.php?{q}"))
            hits += j.get("cardList") or []
            if pg >= (j.get("maxPage") or 1):
                break
        for h in hits:
            if f"/large/{sid}/".upper() not in h["cardThumbFile"].upper():
                continue
            page = fetch(f"{PCG}/card-search/details.php/card/{h['cardID']}/regu/all")
            m = re.search(r"&nbsp;0*(\d+)&nbsp;/&nbsp;", page)
            if m and (int(m.group(1)) == int(num) if num.isdigit() else True):
                url = PCG + h["cardThumbFile"]
                break
    except Exception as e:
        print("  공식 사이트 실패", cid, e)
        return None  # 다음에 다시
    cache[cid] = url
    return url


def main():
    alive = load(ALIVE, {})
    files = {f: load(os.path.join(ASSETS, f), None) for f in ("ja.json", "en.json", "g_digimon.json", "g_riftbound.json", "g_dragonball.json")}
    urls = []
    for f, d in files.items():
        if d is None:
            continue
        if f.startswith("g_"):
            urls += [u for c in d.get("cards", {}).values() for u in c.get("i", {}).values()]
        else:
            urls += list(d.get("cards", {}).values())
    bad = broken_urls(urls, alive)
    save(ALIVE, alive)

    # 포켓몬 일본판·영문판
    official = load(JA_OFFICIAL, {})
    names = {}
    for p in os.listdir(CACHE):
        if p.startswith("tcgdex_ja_"):
            for c in load(os.path.join(CACHE, p), {}).get("cards", []):
                names[c["id"]] = c.get("name")
    for f in ("ja.json", "en.json"):
        d = files[f]
        if not d:
            continue
        fixed = dropped = 0
        for cid, u in list(d["cards"].items()):
            if u not in bad:
                continue
            new = ja_official(cid, names.get(cid), official) if f == "ja.json" and names.get(cid) else None
            if new:
                d["cards"][cid] = new
                fixed += 1
            else:
                del d["cards"][cid]
                dropped += 1
        print(f"  {f}: 공식 그림으로 바꿈 {fixed}, 주소 뺌 {dropped}")
    save(JA_OFFICIAL, official)

    # 디지몬·리프트바운드: 사진 없는 변형 카드는 번호가 같은 일반판 그림
    for f in ("g_digimon.json", "g_riftbound.json", "g_dragonball.json"):
        d = files[f]
        if not d:
            continue
        cards, fixed = d.get("cards", {}), 0
        base = {}
        # 일반판 그림을 먼저, 없으면 같은 번호의 다른 변형 그림
        for c in sorted(cards.values(), key=lambda c: bool(c.get("v"))):
            for ed, u in c.get("i", {}).items():
                if u not in bad:
                    base.setdefault((c["no"], ed), u)
        for c in cards.values():
            for ed, u in list(c.get("i", {}).items()):
                if u in bad:
                    alt = base.get((c["no"], ed))
                    if alt:
                        c["i"][ed] = alt
                        fixed += 1
                    else:
                        del c["i"][ed]
        print(f"  {f}: 일반판 그림으로 바꿈 {fixed}")

    for f, d in files.items():
        if d is not None:
            save(os.path.join(ASSETS, f), d)


if __name__ == "__main__":
    main()
