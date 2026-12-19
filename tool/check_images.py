# 카드 그림 점검 → 게임 총괄 → 관리자 보고서.
# 앱 데이터를 다 만든 뒤(build_data.sh 끝) 돌아서, 앱이 쓰는 것과 같은 규칙으로 카드마다 그림 주소를 만들어 본다.
#   판 점검: 그림 주소가 없는 카드, 그림 주소 표본(새 팩 위주 + 무작위)에 실제로 접속, 새로 생긴 팩
#   게임 총괄: 판 점검을 모아 문제 여부를 정한다
#   보고서: site/report.json (관리자 화면이 읽는다. data/ 밖이라 일반 사용자 폰은 받지 않는다)
#
#   python tool/check_images.py site [빠진 데이터 목록 파일]
#
# 문제로 보는 것: 그림 주소 접속 실패, 그림 없는 카드가 지난 보고서보다 늘어남, 새 팩에 그림 없는 카드, 카드 0장,
#                 서버가 새로 못 만들어 어제 데이터를 쓴 파일.
import datetime, glob, io, json, os, random, sys, urllib.request
from concurrent.futures import ThreadPoolExecutor

SITE = sys.argv[1] if len(sys.argv) > 1 else "site"
FALLBACK = sys.argv[2] if len(sys.argv) > 2 else None
DATA = os.path.join(SITE, "data")
CACHE = os.path.join("tool", ".cache", "g")
PAGES = os.environ.get("PAGES_URL", "https://verca-one.github.io/pokemoney-prices")
KO_IMG = "https://pokemoncard.co.kr/public-assets/home/data/cards.image_www/data/wmimages"
LABEL = {"ko": "한국판", "ja": "일본판", "en": "영문판"}


def load(path):
    try:
        return json.load(io.open(path, encoding="utf-8"))
    except Exception:
        return None


def reachable(url):
    req = urllib.request.Request(url, headers={"User-Agent": "card-price-scanner/1.0", "Range": "bytes=0-0"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status < 400
    except Exception:
        return False


# ── 판 점검: 앱과 같은 규칙으로 {카드ID: 그림 주소 또는 None}, {팩코드: (팩 이름, [카드ID])} ──

def poke_ko():
    ko = load(os.path.join(DATA, "ko.json")) or {}
    sets, imgs, packs = ko.get("sets", {}), {}, {}
    for cid in ko.get("cards", {}):
        sid, num = cid.rsplit("-", 1)
        s = sets.get(sid)
        imgs[cid] = None if s is None else (
            f"{KO_IMG}/{s['dir']}/{s.get('f') or s['dir'].split('/')[-1]}_{num.zfill(s.get('w', 3))}.{s['ext']}?w=300")
        packs.setdefault(sid, ((s or {}).get("name", sid), []))[1].append(cid)
    return imgs, packs


def poke_tcgdex(lang):
    extra = (load(os.path.join(DATA, f"{lang}.json")) or {}).get("cards", {})
    imgs, packs = {}, {}
    for f in sorted(glob.glob(os.path.join(CACHE, f"tcgdex_{lang}_*.json"))):
        d = load(f) or {}
        for c in d.get("cards", []):
            imgs[c["id"]] = (c["image"] + "/low.webp") if c.get("image") else extra.get(c["id"])
            packs.setdefault(d["id"], (d.get("name", d["id"]), []))[1].append(c["id"])
    return imgs, packs


def onepiece(ed):
    op = load(os.path.join(DATA, "op.json")) or {}
    names = {sid.replace("-", ""): (sid, s.get(ed) or sid) for sid, s in op.get("sets", {}).items()}
    imgs, packs = {}, {}
    for cid, v in op.get(ed, {}).items():
        if ed == "ko":
            imgs[cid] = f"https://onepiece-cardgame.kr/fileDownload?downname={v[1]}" if len(v) > 1 and v[1] else None
        else:
            host = "https://www.onepiece-cardgame.com" if ed == "ja" else "https://en.onepiece-cardgame.com"
            imgs[cid] = f"{host}/images/cardlist/card/{cid}.png"
        sid, name = names.get(cid.split("-")[0], (cid.split("-")[0], cid.split("-")[0]))
        packs.setdefault(sid, (name, []))[1].append(cid)
    return imgs, packs


def game(file, ed):
    g = load(os.path.join(DATA, file)) or {}
    cards, names = g.get("cards", {}), {s[0]: s[1] for s in g.get("sets", {}).get(ed, [])}
    imgs, packs = {}, {}
    for code, ids in g.get("packs", {}).get(ed, {}).items():
        packs[code] = (names.get(code, code), ids)
        for cid in ids:
            i = (cards.get(cid) or {}).get("i", {})
            imgs[cid] = i.get(ed) or i.get("en") or i.get("ko")
    return imgs, packs


GAMES = [
    ("포켓몬", ["ko.json", "ja.json", "en.json"], {"ko": poke_ko, "ja": lambda: poke_tcgdex("ja"), "en": lambda: poke_tcgdex("en")}),
    ("원피스", ["op.json"], {ed: (lambda ed=ed: onepiece(ed)) for ed in ("ko", "ja", "en")}),
    ("디지몬", ["g_digimon.json"], {ed: (lambda ed=ed: game("g_digimon.json", ed)) for ed in ("ko", "en")}),
    ("리프트바운드", ["g_riftbound.json"], {ed: (lambda ed=ed: game("g_riftbound.json", ed)) for ed in ("ko", "en")}),
    ("드래곤볼", ["g_dragonball.json"], {ed: (lambda ed=ed: game("g_dragonball.json", ed)) for ed in ("ja", "en")}),
]


def check_edition(gname, ed, make, prev):
    imgs, packs = make()
    missing = [cid for cid, u in imgs.items() if not u]
    old = set(prev.get("packs", [])) if prev else None
    new = [code for code in packs if old is not None and code not in old]
    # 표본: 새 팩 카드 위주 + 무작위, 모두 20장
    with_img = [cid for cid, u in imgs.items() if u]
    pick = [cid for code in new for cid in packs[code][1] if imgs.get(cid)][:10]
    rnd = random.Random(datetime.date.today().toordinal())
    pick += rnd.sample(with_img, min(20 - len(pick), len(with_img)))
    with ThreadPoolExecutor(8) as ex:
        res = list(ex.map(lambda cid: reachable(imgs[cid]), pick))
    broken = [{"id": cid, "url": imgs[cid]} for cid, ok in zip(pick, res) if not ok]
    by_pack = sorted(((packs[c][0], sum(1 for x in packs[c][1] if not imgs.get(x))) for c in packs), key=lambda x: -x[1])
    new_packs = [{"name": packs[c][0], "cards": len(packs[c][1]),
                  "missing": sum(1 for x in packs[c][1] if not imgs.get(x))} for c in new]
    problems = []
    if not imgs:
        problems.append("카드가 0장이에요")
    if broken:
        problems.append(f"그림 주소 {len(broken)}/{len(pick)}개가 열리지 않아요")
    if prev and len(missing) > prev.get("missing", 0):
        problems.append(f"그림 없는 카드가 {prev.get('missing', 0)} → {len(missing)}장으로 늘었어요")
    for p in new_packs:
        if p["missing"]:
            problems.append(f"새 팩 '{p['name']}' 에 그림 없는 카드 {p['missing']}장")
    print(f"  {gname} {LABEL[ed]}: 카드 {len(imgs)} 그림 없음 {len(missing)} 접속 실패 {len(broken)}/{len(pick)} 새 팩 {len(new)}")
    return {"ed": ed, "label": LABEL[ed], "cards": len(imgs), "missing": len(missing), "missing_ids": missing[:40],
            "missing_by_pack": [{"name": n, "missing": m} for n, m in by_pack if m][:15],
            "checked": len(pick), "broken": broken, "new_packs": new_packs, "packs": list(packs),
            "problems": problems, "ok": not problems}


def main():
    try:
        with urllib.request.urlopen(f"{PAGES}/report.json", timeout=20) as r:
            prev = json.loads(r.read())
    except Exception:
        prev = {}
    prev_eds = {(g["game"], e["ed"]): e for g in prev.get("games", []) for e in g["eds"]}
    fell_back = set(open(FALLBACK).read().split()) if FALLBACK and os.path.exists(FALLBACK) else set()
    games = []
    for gname, files, eds in GAMES:
        res = [check_edition(gname, ed, make, prev_eds.get((gname, ed))) for ed, make in eds.items()]
        # 게임 총괄: 판 점검을 모으고, 서버가 새로 못 만든 파일을 더한다
        notes = [f"{f} 를 새로 못 만들어 어제 데이터를 그대로 썼어요" for f in files if f.removesuffix(".json") in fell_back]
        ok = all(e["ok"] for e in res) and not notes
        games.append({"game": gname, "ok": ok, "notes": notes, "eds": res,
                      "summary": "문제없음" if ok else f"문제 {sum(len(e['problems']) for e in res) + len(notes)}건"})
        print(gname, "총괄:", games[-1]["summary"])
    report = {"updated": datetime.datetime.now(datetime.timezone.utc).isoformat(),
              "ok": all(g["ok"] for g in games), "games": games}
    json.dump(report, io.open(os.path.join(SITE, "report.json"), "w", encoding="utf-8"), ensure_ascii=False)
    print("보고서:", "문제없음" if report["ok"] else "문제 있음")


if __name__ == "__main__":
    main()
