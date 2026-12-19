#!/usr/bin/env bash
# 앱 데이터(카드 이름·그림·팩 목록·팩 그림)를 매일 다시 만들어 site/data 로 올린다.
# 앱은 시작할 때 시세 서버의 data/*.json 을 받고(바뀌었을 때만), 실패하면 앱에 든 것을 쓴다.
# tool/.cache 와 assets 는 실행 사이에 캐시로 이어 가서, 카드 한 장씩 받는 정보는 새로 생긴 것만 받는다.
set -u
mkdir -p assets/packs assets/g_packs assets/op_packs tool/.cache/g tool/.cache/op site/data

# 새 팩·새 카드가 생길 수 있는 목록 캐시는 매일 새로 받는다
rm -f tool/.cache/goods.json tool/.cache/product_images.json \
      tool/.cache/op/*_series.json tool/.cache/op/*_products.json \
      tool/.cache/g/tcg_* tool/.cache/g/tcgdex_* tool/.cache/g/digimon_kr_* tool/.cache/g/riftbound_*

# 디지몬 한국 공식 사이트는 서버(GitHub) 접속을 막는다 → PC 가 매주 받아 올린 목록·팩 그림을 쓴다 (tool/digimon_kr_upload.ps1)
cp seed/digimon_kr/*.json tool/.cache/g/ 2>/dev/null
cp seed/g_packs/* assets/g_packs/ 2>/dev/null

run() { echo "::group::$1"; timeout 90m python "tool/$1.py" "${@:2}" || echo "::warning::$1 실패 — 어제 만든 데이터를 그대로 올린다"; echo "::endgroup::"; }
run build_ko          # 포켓몬 한국판 (pokemoncard.co.kr) → assets/ko.json, packs/
run build_ja_ko       # 일본어 → 한글 카드 이름 사전 (ko.json 필요)
run build_en          # 포켓몬 영문판 빠진 그림·팩 그림 → assets/en.json
run build_ja          # 포켓몬 일본판 그림·상품번호·팩 그림 → assets/ja.json
run build_op          # 원피스 한국·일본·영문 공식 → assets/op.json, op_packs/
run build_games       # 디지몬·리프트바운드·드래곤볼 → assets/g_*.json, g_packs/
run fix_images        # 안 열리는 거래소 사진 → 공식 그림·일반판 그림으로 (tool/.cache/img_alive.json)

# 공식 사이트가 서버 접속을 막거나 일부만 주면 데이터가 크게 준다(예: 디지몬 한국판 0개).
# 그럴 땐 기준(seed/ = 앱에 넣은 정상 데이터, 또는 어제 올린 것 중 큰 쪽)을 그대로 올린다.
for f in ko ja_ko en ja op g_digimon g_riftbound g_dragonball; do
  curl -sf "$PAGES_URL/data/$f.json" -o "/tmp/pub_$f.json" || rm -f "/tmp/pub_$f.json"
  base="seed/$f.json"
  [ -f "/tmp/pub_$f.json" ] && [ "$(stat -c%s "/tmp/pub_$f.json")" -gt "$(stat -c%s "$base" 2>/dev/null || echo 0)" ] && base="/tmp/pub_$f.json"
  new="assets/$f.json"
  if [ ! -f "$new" ] || [ "$(stat -c%s "$new")" -lt $(( $(stat -c%s "$base" 2>/dev/null || echo 0) * 8 / 10 )) ]; then
    echo "::warning::$f.json 이 기준보다 크게 줄어 기준 데이터를 올린다"
    echo "$f" >> /tmp/fallback.txt
    [ -f "$base" ] && cp "$base" "site/data/$f.json"
  else
    cp "$new" site/data/
  fi
done
cp -r assets/packs assets/g_packs assets/op_packs site/data/
python - <<'PY'
import datetime, json, os
files = sorted(f for f in os.listdir("site/data") if f.endswith(".json"))
json.dump({"updated": datetime.datetime.now(datetime.timezone.utc).isoformat(), "files": files},
          open("site/data/index.json", "w"))
print("앱 데이터", files)
PY
# 카드 그림 점검 → 게임 총괄 → 관리자 보고서 (site/report.json)
python tool/check_images.py site /tmp/fallback.txt || echo "::warning::그림 점검 실패"
# 포켓원피 인기카드 (7일 상승률, site/popular.json)
python tool/build_popular.py site state || echo "::warning::인기카드 실패"
# 관리자 시세 기록 (상품별 카드 시세·믿음정도, site/records + 저장소 records/ 에 매일 커밋)
python tool/build_records.py site state records || echo "::warning::시세 기록 실패"
# 포켓몬 등급 카드 시세 PSA·CGC·BGS (PokemonPriceTracker 무료 하루 45장, 저장소 records/graded.json 에 이어 쌓음)
python tool/build_graded.py site state records || echo "::warning::등급 시세 실패"
