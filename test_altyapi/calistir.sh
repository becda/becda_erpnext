#!/usr/bin/env bash
# ERPNext v15 (Docker) + becda_erpnext: kurulum, birim/akis testleri ve gercek yerel Becda API'siyle uctan uca deneme.
# Kullanim (depo kokunden):  bash eklentiler/becda_erpnext/test_altyapi/calistir.sh [--temizle]
#   --temizle : sonunda konteynerleri ve hacimleri siler (yoksa ekran goruntusu icin acik kalir: http://localhost:8086, Administrator/admin)
# Canli api.becda.com KULLANILMAZ: depodaki API sunucusu gecici veriyle 18497 portunda baslatilir.
set -u
export MSYS_NO_PATHCONV=1
BURA="$(cd "$(dirname "$0")" && (pwd -W 2>/dev/null || pwd))"
KOK="$(cd "$BURA/../../.." && (pwd -W 2>/dev/null || pwd))"
PORT=18497
SITE=becda.localhost
TMP="$(mktemp -d)"; TMPW="$(cygpath -m "$TMP" 2>/dev/null || echo "$TMP")"
DC="docker compose -f $BURA/docker-compose.yml"
SONUC=0

bitir() {
  [ -n "${API_PID:-}" ] && kill "$API_PID" >/dev/null 2>&1
  [ "${1:-}" = "--temizle" ] && $DC down -v >/dev/null 2>&1
  rm -rf "$TMP"
}
trap 'bitir "${TEMIZLE:-}"' EXIT
[ "${1:-}" = "--temizle" ] && TEMIZLE=--temizle

python "$KOK/eklentiler/becda_odoo/test_altyapi/yerel_api.py" --port $PORT --cikti "$TMPW/kimlik.json" >"$TMP/api.log" 2>&1 &
API_PID=$!
for _ in $(seq 1 60); do [ -s "$TMP/kimlik.json" ] && break; sleep 0.5; done
[ -s "$TMP/kimlik.json" ] || { echo "yerel API baslamadi"; cat "$TMP/api.log"; exit 2; }
T=$(python -c "import json;print(json.load(open(r'$TMPW/kimlik.json'))['tenant'])")
K=$(python -c "import json;print(json.load(open(r'$TMPW/kimlik.json'))['key'])")

$DC up -d >/dev/null 2>&1 || { echo "docker compose basarisiz"; exit 2; }
for _ in $(seq 1 60); do $DC exec -T backend bash -c "test -f sites/common_site_config.json" 2>/dev/null && break; sleep 2; done
if ! $DC exec -T backend bash -c "test -d sites/$SITE"; then
  echo "=== site kuruluyor (birkac dakika) ==="
  $DC exec -T backend bench new-site $SITE --mariadb-user-host-login-scope='%' --db-root-password admin \
    --admin-password admin --install-app erpnext --set-default >"$TMP/site.log" 2>&1 || { tail -20 "$TMP/site.log"; exit 1; }
fi
$DC exec -T backend bash -c "bench --site $SITE list-apps | grep -q becda_erpnext || bench --site $SITE install-app becda_erpnext" || SONUC=1
$DC restart backend queue-short scheduler >/dev/null 2>&1

echo "=== saf mantik testleri ==="
(cd "$BURA/.." && python -c "import sys,types; m=types.ModuleType('becda_erpnext'); m.__path__=['becda_erpnext']; sys.modules['becda_erpnext']=m; import unittest; from becda_erpnext.tests import test_logic; r=unittest.main(module=test_logic, exit=False, argv=['x']).result; sys.exit(not r.wasSuccessful())") || SONUC=1

echo "=== Frappe testleri (sahte Becda) ==="
$DC exec -T backend bash -c "bench --site $SITE set-config allow_tests true >/dev/null && bench --site $SITE run-tests --app becda_erpnext" >"$TMP/test.log" 2>&1 || SONUC=1
grep -E "^Ran|^OK|FAIL|Error" "$TMP/test.log"

echo "=== uctan uca (gercek yerel API) ==="
# yerel API konteynerin disinda, http ile: yalniz bu test makinesinde izin ver
$DC exec -T backend bench --site $SITE set-config -p becda_allow_insecure_http 1 >/dev/null
bash "$BURA/calistir_py.sh" kur "url='http://host.docker.internal:$PORT', tenant='$T', key='$K'" | tail -1
$DC exec -T backend bench --site $SITE execute becda_erpnext.becda.doctype.becda_settings.becda_settings.test_connection | tail -1
bash "$BURA/calistir_py.sh" gecmis "n=12" >/dev/null && sleep 15
bash "$BURA/calistir_py.sh" ozet | python -c "import json,sys; d=json.load(sys.stdin); print('ogretilen satir:', d['complete'], '/', d['submitted_lines'], ' kayit:', d['records_taught'])"
bash "$BURA/calistir_py.sh" taslak | python -c "import json,sys; d=json.load(sys.stdin); [print(k, v['account'][:2], v['cost_center_s'][:2]) for k,v in d.items()]"
bash "$BURA/calistir_py.sh" az_gorulen "ogret=1" >/dev/null && bash "$BURA/calistir_py.sh" celiski | head -12
echo "Sonuc: $SONUC"
exit $SONUC
