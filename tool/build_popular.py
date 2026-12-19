# 포켓원피 인기카드: 게임·언어판마다 7일 전보다 많이 오른 카드 (시세 서버, build_data.sh 끝에서 돈다).
#
#   python tool/build_popular.py <사이트 폴더=site> <상태 폴더=state>
#
# 시세: build_history.py 가 남긴 TCGPlayer 일별 보관 요약(<상태>/arch/<날짜>.json.gz, 최근 31일은 매일).
# 기준(회의 결정 2026-11-29):
#   - 7일 전 대비 상승률(%) 순
#   - 지금 시세 1만 원 상당 이상
#   - 최근 30일 중 시세가 바뀐 날 10일 이상 (거래량 자료가 없어 거래 활발도를 어림한다)
#   - 언어판마다 50장 (앱은 20장, 더보기 50장)
# 카드 짝: 포켓몬 일본판 ja.json pids, 영문판 en.json pids, 원피스 op.json pids, 디지몬·리프트바운드는 카드 ID = 상품번호.
# 포켓몬 한국판은 같은 번호의 일본판 카드 시세를 쓰므로(앱과 같은 규칙) 일본판 목록에서 한국판에 있는 카드만.
# 출력: <사이트>/popular.json {"updated", "rate", "lists": {"pokemon_ko": [...], ...}}
#       항목 {"id", "n": 이름, "i": 그림, "no": 번호, "p": 상승률, "now": 지금(USD), "ago": 7일 전(USD), "c": 바뀐 날 수}
import datetime, glob, gzip, io, json, os, sys, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS = os.path.join(ROOT, "assets")
CACHE = os.path.join(ROOT, "tool", ".cache", "g")
MIN_KRW, MIN_CHANGES, TOP = 10000, 10, 50


def load(p, default=None):
    try:
        return json.load(io.open(p, encoding="utf-8"))
    except Exception:
        return default


def krw_rate():
    try:
        req = urllib.request.Request("https://open.er-api.com/v6/latest/USD", headers={"User-Agent": "card-price-scanner/1.0"})
        return float(json.load(urllib.request.urlopen(req, timeout=20))["rates"]["KRW"])
    except Exception:
        return 1400.0  # 환율을 못 받으면 어림값 (1만 원 기준에만 쓴다)


def series(state):
    """{분류: {상품번호: [센트 또는 None, ...]}} 최근 31일 (날짜 순)."""
    files = sorted(glob.glob(os.path.join(state, "arch", "*.json.gz")))[-31:]
    days = [json.load(gzip.open(f, "rt")) for f in files]
    out = {}
    for cat in ("3", "63", "68", "85", "89", "80"):
        pids = {pid for d in days for pid in d.get(cat, {})}
        out[cat] = {pid: [d.get(cat, {}).get(pid) for d in days] for pid in pids}
    return out, len(days)


def movers(prices, rate, ndays):
    """{상품번호: (상승률, 지금, 7일 전, 바뀐 날)} 기준을 넘는 것만."""
    need = MIN_CHANGES if ndays >= 30 else max(3, MIN_CHANGES * ndays // 30)  # 기록이 짧을 땐 비율로
    out = {}
    for pid, vals in prices.items():
        known = [(i, v) for i, v in enumerate(vals) if v]
        if len(known) < 2:
            continue
        last_i, now = known[-1]
        ago = next((v for i, v in reversed(known) if i <= last_i - 7), None)
        if not ago or now / 100 * rate < MIN_KRW:
            continue
        changes = sum(1 for (_, a), (_, b) in zip(known, known[1:]) if a != b)
        if changes < need or now <= ago:
            continue
        out[pid] = (now / ago - 1, now / 100, ago / 100, changes)
    return out


def ranked(entries):
    return sorted(entries, key=lambda e: -e["p"])[:TOP]


def entry(cid, name, img, no, m):
    p, now, ago, c = m
    return {"id": cid, "n": name or cid, "i": img or "", "no": no, "p": round(p, 4), "now": now, "ago": ago, "c": c}


def main():
    site = sys.argv[1] if len(sys.argv) > 1 else "site"
    state = sys.argv[2] if len(sys.argv) > 2 else "state"
    rate = krw_rate()
    s, ndays = series(state)
    print("인기카드: 보관 시세", ndays, "일, 환율", rate)
    lists = {}

    # 포켓몬: TCGdex 세트 캐시에서 이름·번호·그림
    for lang, cat, extra in (("ja", "85", "ja.json"), ("en", "3", "en.json")):
        data = load(os.path.join(ASSETS, extra), {}) or {}
        by_pid = {}
        for cid, pid in data.get("pids", {}).items():
            by_pid.setdefault(str(pid), []).append(cid)
        meta = {}
        for f in glob.glob(os.path.join(CACHE, f"tcgdex_{lang}_*.json")):
            for c in (load(f, {}) or {}).get("cards", []):
                meta[c["id"]] = c
        m = movers(s.get(cat, {}), rate, ndays)
        rows = []
        for pid, mv in m.items():
            for cid in by_pid.get(pid, []):
                c = meta.get(cid, {})
                img = data.get("cards", {}).get(cid) or (c["image"] + "/low.webp" if c.get("image") else "")
                rows.append(entry(cid, c.get("name"), img, c.get("localId", cid.rsplit("-", 1)[-1]), mv))
        lists[f"pokemon_{lang}"] = ranked(rows)
        if lang == "ja":
            ko = (load(os.path.join(ASSETS, "ko.json"), {}) or {}).get("cards", {})
            lists["pokemon_ko"] = ranked([dict(r, n=ko[r["id"]]) for r in rows if r["id"] in ko])

    # 원피스: 언어판마다 공식 이름이 있는 카드만 (영문판은 전부)
    op = load(os.path.join(ASSETS, "op.json"), {}) or {}
    by_pid = {}
    for cid, pid in op.get("pids", {}).items():
        by_pid.setdefault(str(pid), []).append(cid)
    m = movers(s.get("68", {}), rate, ndays)
    for ed in ("ko", "ja", "en"):
        rows = []
        for pid, mv in m.items():
            for cid in by_pid.get(pid, []):
                names = op.get(ed, {})
                if ed != "en" and cid not in names:
                    continue
                v = names.get(cid) or op.get("en", {}).get(cid)
                name = v[0] if isinstance(v, list) else v
                rows.append(entry(cid, name, "", cid.split("_")[0], mv))
        lists[f"onepiece_{ed}"] = ranked(rows)

    # 디지몬·리프트바운드: 카드 ID = 상품번호. 언어판 팩에 든 카드만
    for gid, cat in (("digimon", "63"), ("riftbound", "89"), ("dragonball", "80")):
        g = load(os.path.join(ASSETS, f"g_{gid}.json"), {}) or {}
        cards = g.get("cards", {})
        m = movers(s.get(cat, {}), rate, ndays)
        for ed in g.get("editions", ["ko", "en"]):
            inside = {cid for ids in g.get("packs", {}).get(ed, {}).values() for cid in ids}
            rows = []
            for pid, mv in m.items():
                c = cards.get(pid)
                if not c or pid not in inside:
                    continue
                i = c.get("i", {})
                n = c.get("n", {})
                rows.append(entry(pid, n.get(ed) or n.get("en"), i.get(ed) or i.get("en") or i.get("ko"), c.get("no", ""), mv))
            lists[f"{gid}_{ed}"] = ranked(rows)

    out = {"updated": datetime.datetime.now(datetime.timezone.utc).isoformat(), "rate": rate, "lists": lists}
    json.dump(out, io.open(os.path.join(site, "popular.json"), "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    print("인기카드", {k: len(v) for k, v in lists.items()})


if __name__ == "__main__":
    main()
