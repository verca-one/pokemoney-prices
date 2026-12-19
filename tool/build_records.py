# 관리자 시세 기록: 게임·언어판마다 상품(팩)별 카드 시세와 믿음정도 (시세 서버, build_data.sh 끝에서 돈다).
#
#   python tool/build_records.py <사이트 폴더=site> <상태 폴더=state> [기록 폴더=records]
#
# 시세: build_history.py 가 남긴 TCGPlayer 일별 보관 요약(<상태>/arch/<날짜>.json.gz, 최근 31일)의 마지막 값.
# 믿음정도(회의 결정 2026-11-30):
#   g 초록 = 그 나라 돈으로 직접 거래된 시세 (영문판 달러), 최근 30일 중 시세가 바뀐 날 10일 이상
#   o 주황 = 그 나라 돈으로 직접 거래됐지만 바뀐 날이 10일 미만 (거래가 뜸함)
#   r 빨강 = 환율로 바꾼 값(일본판 엔) 또는 다른 판 시세를 빌려 쓴 값(한국판 원)
# 출력: <사이트>/records/<게임>_<언어판>.json 과 <사이트>/records/index.json (관리자 화면이 읽음)
#       <기록 폴더>/ 에도 같은 파일 (워크플로가 저장소에 매일 커밋 → GitHub 에 날마다 남는다)
# 파일: {"updated", "game", "ed", "cur", "rate", "src", "packs": [{"id", "n", "cards": [{"id", "n", "no", "i", "v": 나라 돈, "usd", "t", "c"}]}]}
import datetime, glob, io, json, os, shutil, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_popular import ASSETS, CACHE, MIN_CHANGES, load, series  # 같은 시세 보관·같은 기준

NO_PACK = "기타"


def rates():
    import urllib.request
    try:
        req = urllib.request.Request("https://open.er-api.com/v6/latest/USD", headers={"User-Agent": "card-price-scanner/1.0"})
        r = json.load(urllib.request.urlopen(req, timeout=20))["rates"]
        return {"KRW": float(r["KRW"]), "JPY": float(r["JPY"]), "USD": 1.0}
    except Exception:
        return {"KRW": 1400.0, "JPY": 150.0, "USD": 1.0}  # 어림값


def latest(prices):
    """{상품번호: (마지막 달러, 바뀐 날 수)}"""
    out = {}
    for pid, vals in prices.items():
        known = [v for v in vals if v]
        if known:
            out[pid] = (known[-1] / 100, sum(1 for a, b in zip(known, known[1:]) if a != b))
    return out


def trust(ed, changes):
    if ed != "en":
        return "r"
    return "g" if changes >= MIN_CHANGES else "o"


SRC = {
    "en": "TCGPlayer(최대 카드 거래소) 달러 시세 그대로",
    "ja": "TCGPlayer(최대 카드 거래소) 달러 시세를 오늘 환율로 엔화 환산",
}


def card(cid, name, no, img, m, ed, rate, cur):
    usd, c = m
    return {"id": cid, "n": name or cid, "no": no, "i": img or "", "v": round(usd * rate[cur], 2),
            "usd": usd, "t": trust(ed, c), "c": c}


def packs_out(groups, order):
    """groups {팩ID: (이름, [카드])}, order: 팩ID 순서(최신 먼저)."""
    ids = [p for p in order if p in groups] + sorted(p for p in groups if p not in order)
    return [{"id": p, "n": groups[p][0], "cards": sorted(groups[p][1], key=lambda c: -c["usd"])} for p in ids if groups[p][1]]


def main():
    site = sys.argv[1] if len(sys.argv) > 1 else "site"
    state = sys.argv[2] if len(sys.argv) > 2 else "state"
    keep = sys.argv[3] if len(sys.argv) > 3 else "records"
    rate = rates()
    s, ndays = series(state)
    files = {}
    CUR = {"en": "USD", "ja": "JPY", "ko": "KRW"}

    def put(game, ed, src, packs):
        files[f"{game}_{ed}"] = {"game": game, "ed": ed, "cur": CUR[ed], "rate": rate[CUR[ed]], "src": src, "packs": packs}

    # 포켓몬 영문판·일본판: TCGdex 세트 캐시(이름·번호·출시일) + en/ja.json pids
    ja_groups = {}
    for lang, cat in (("en", "3"), ("ja", "85")):
        data = load(os.path.join(ASSETS, f"{lang}.json"), {}) or {}
        m = latest(s.get(cat, {}))
        meta, sets = {}, {}
        for f in glob.glob(os.path.join(CACHE, f"tcgdex_{lang}_*.json")):
            j = load(f, {}) or {}
            if j.get("id"):
                sets[j["id"]] = (j.get("name") or j["id"], j.get("releaseDate") or "")
            for c in j.get("cards", []):
                meta[c["id"]] = c
        groups = {}
        for cid, pid in data.get("pids", {}).items():
            mv = m.get(str(pid))
            if not mv:
                continue
            sid = cid.rsplit("-", 1)[0]
            c = meta.get(cid, {})
            img = data.get("cards", {}).get(cid) or (c["image"] + "/low.webp" if c.get("image") else "")
            groups.setdefault(sid, (sets.get(sid, (sid,))[0], []))[1].append(
                card(cid, c.get("name"), c.get("localId", cid.rsplit("-", 1)[-1]), img, mv, lang, rate, CUR[lang]))
        order = sorted(sets, key=lambda k: sets[k][1], reverse=True)
        put("pokemon", lang, SRC[lang], packs_out(groups, order))
        if lang == "ja":
            ja_groups = groups
    # 포켓몬 한국판: 같은 번호 일본판 시세를 원화로 (앱과 같은 규칙)
    ko = load(os.path.join(ASSETS, "ko.json"), {}) or {}
    kg = {}
    for sid, (_, cards) in ja_groups.items():
        for c in cards:
            if c["id"] in ko.get("cards", {}):
                kg.setdefault(sid, ((ko.get("sets", {}).get(sid) or {}).get("name") or sid, []))[1].append(
                    dict(c, n=ko["cards"][c["id"]], v=round(c["usd"] * rate["KRW"]), t="r"))
    ko_order = sorted(ko.get("sets", {}), key=lambda k: -(ko["sets"][k].get("o") or 0))
    put("pokemon", "ko", "한국판 시세가 없어 같은 번호 일본판 TCGPlayer(최대 카드 거래소) 달러 시세를 원화 환산", packs_out(kg, ko_order))

    # 원피스: 카드 번호 앞(OP15-001 → OP-15)이 상품. 한국판·일본판은 영문판 시세를 빌려 씀
    op = load(os.path.join(ASSETS, "op.json"), {}) or {}
    m = latest(s.get("68", {}))
    sets = op.get("sets", {})

    def op_set(cid):
        head = cid.split("-")[0]
        k = head[:-2] + "-" + head[-2:] if head[-2:].isdigit() else head
        return k if k in sets else NO_PACK

    for ed in ("en", "ja", "ko"):
        names = op.get(ed, {})
        groups = {}
        for cid, pid in op.get("pids", {}).items():
            mv = m.get(str(pid))
            if not mv or (ed != "en" and cid not in names):
                continue
            v = names.get(cid) or op.get("en", {}).get(cid)
            sid = op_set(cid)
            groups.setdefault(sid, ((sets.get(sid) or {}).get(ed) or sid, []))[1].append(
                card(cid, v[0] if isinstance(v, list) else v, cid.split("_")[0], "", mv, ed, rate, CUR[ed]))
        src = SRC["en"] if ed == "en" else f"{'일본판' if ed == 'ja' else '한국판'} 시세가 없어 영문판 TCGPlayer(최대 카드 거래소) 달러 시세를 환산"
        put("onepiece", ed, src, packs_out(groups, list(sets)))

    # 디지몬·리프트바운드: 앱 데이터의 언어판 팩 목록 그대로
    for gid, cat in (("digimon", "63"), ("riftbound", "89"), ("dragonball", "80")):
        g = load(os.path.join(ASSETS, f"g_{gid}.json"), {}) or {}
        m = latest(s.get(cat, {}))
        cards = g.get("cards", {})
        for ed in g.get("editions", ["en", "ko"]):
            names = {x[0]: x[1] for x in g.get("sets", {}).get(ed, [])}
            groups = {}
            for sid, ids in g.get("packs", {}).get(ed, {}).items():
                for cid in ids:
                    c, mv = cards.get(cid), m.get(cid)
                    if not c or not mv:
                        continue
                    n, i = c.get("n", {}), c.get("i", {})
                    groups.setdefault(sid, (names.get(sid) or sid, []))[1].append(
                        card(cid, n.get(ed) or n.get("en"), c.get("no", ""), i.get(ed) or i.get("en") or i.get("ko"), mv, ed, rate, CUR[ed]))
            src = SRC["en"] if ed == "en" else f"{'일본판' if ed == 'ja' else '한국판'} 시세가 없어 영문판 TCGPlayer(최대 카드 거래소) 달러 시세를 원화 환산"
            put(gid, ed, src, packs_out(groups, list(names)))

    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    out = os.path.join(site, "records")
    os.makedirs(out, exist_ok=True)
    index = {"updated": now, "days": ndays, "files": {}}
    for k, v in files.items():
        v["updated"] = now
        n = sum(len(p["cards"]) for p in v["packs"])
        index["files"][k] = {"packs": len(v["packs"]), "cards": n,
                             "g": sum(1 for p in v["packs"] for c in p["cards"] if c["t"] == "g"),
                             "o": sum(1 for p in v["packs"] for c in p["cards"] if c["t"] == "o"),
                             "r": sum(1 for p in v["packs"] for c in p["cards"] if c["t"] == "r")}
        # 한 줄에 카드 하나: 저장소에서 날마다 바뀐 시세가 줄 단위로 보인다
        with io.open(os.path.join(out, f"{k}.json"), "w", encoding="utf-8") as f:
            head = {x: v[x] for x in v if x != "packs"}
            f.write("{" + json.dumps(head, ensure_ascii=False)[1:-1] + ',"packs":[\n')
            for pi, p in enumerate(v["packs"]):
                f.write('{"id":%s,"n":%s,"cards":[\n' % (json.dumps(p["id"], ensure_ascii=False), json.dumps(p["n"], ensure_ascii=False)))
                f.write(",\n".join(json.dumps(c, ensure_ascii=False, separators=(",", ":")) for c in p["cards"]))
                f.write("\n]}" + ("," if pi < len(v["packs"]) - 1 else "") + "\n")
            f.write("]}\n")
    json.dump(index, io.open(os.path.join(out, "index.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    if keep:
        shutil.rmtree(keep, ignore_errors=True)
        shutil.copytree(out, keep)
    print("시세 기록", {k: (v["packs"], v["cards"]) for k, v in index["files"].items()})


if __name__ == "__main__":
    main()
