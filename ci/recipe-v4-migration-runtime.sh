#!/data/data/com.termux/files/usr/bin/bash
# Migración real (Nix real) de un perfil canónico pre-v4 a Recipe v4 y rollback.
#
# Se ejecuta dentro de Termux Runtime sobre un bootstrap privado Recipe v4. No
# simula Nix: crea un perfil alternativo con elementos canónicos v1
# (`originalUrl=flake:termux`, instalados con Nix real desde un flake v1
# firmado/exportado), le añade un paquete v4 ya en el catálogo privado y
# ejecuta `termux-nix migrate-profile` para:
#   - planificar en dry-run sin mutar (selección explícita);
#   - reemplazar los elementos canónicos v1 por v4 (mismo attr, nuevo
#     outPath/drvPath del catálogo v4 privado), conservando el v4 ya presente;
#   - comprobar que el plan registra identidades antiguas y objetivo exactas;
#   - revertir con --rollback restaurando el perfil v1 y los metadatos;
#   - repetir el rollback de forma idempotente.
set -uo pipefail

PREFIX=${PREFIX:-/data/data/com.termux/files/usr}
HOME=${HOME:-/data/data/com.termux/files/home}
export PREFIX HOME
export PATH="$PREFIX/bin:$PREFIX/nix/bin:$PREFIX/nix/var/nix/profiles/default/bin:/system/bin:/system/xbin:$PATH"

EVID=${EVID:-$HOME/rv4-migration-evidence}
LOGS="$EVID/logs"
mkdir -p "$EVID" "$LOGS"
RESULTS="$EVID/results.tsv"
printf 'id\trc\tdetail\n' > "$RESULTS"
PASS=0
FAIL=0
ok() { PASS=$((PASS + 1)); printf 'PASS: %s\n' "$1"; }
bad() { FAIL=$((FAIL + 1)); printf 'FAIL: %s\n' "$1"; }
record() { printf '%s\t%s\t%s\n' "$1" "$2" "$3" >> "$RESULTS"; }
run_cmd() {
  local id=$1 t=$2
  shift 2
  local log="$LOGS/$id.log" rc
  timeout -k 15 "$t" "$@" > "$log" 2>&1
  rc=$?
  if [ "$rc" -eq 0 ]; then ok "$id"; else
    bad "$id (rc=$rc)"
    printf -- '--- tail %s (rc=%s) ---\n' "$id" "$rc"
    tail -n 80 "$log" 2>/dev/null || true
    printf -- '--- end %s ---\n' "$id"
  fi
  record "$id" "$rc" "$*"
  return "$rc"
}

EXPECTED=${EXPECTED:-$HOME/rv4-expected-v4.json}
CACHE_DIR=${RV4_PRIVATE_CACHE_DIR:-$HOME/rv4-private-cache}
CACHE_PORT=${RV4_PRIVATE_CACHE_PORT:-18080}
ALT_PROFILE=${ALT_PROFILE:-$HOME/rv4-prev4-profile}
V1_EXPORT=${V1_EXPORT:-$HOME/rv4-v1-export.nar}
V1_FLAKE_TAR=${V1_FLAKE_TAR:-$HOME/rv4-v1-flake.tar.gz}
V1_FLAKE=${V1_FLAKE:-$HOME/rv4-v1-flake}
CONF="$PREFIX/nix/etc"
export NIX_CONF_DIR="$CONF"
REGISTRY="$CONF/flake-registry.json"
PROFILE="$PREFIX/nix/var/nix/profiles/default"
export TERMUX_NIX_ARCH="${TERMUX_NIX_ARCH:-$(uname -m)}"
SYSTEM="${TERMUX_NIX_ARCH}-android"

echo "== migración Recipe v4: backend=${RV4_BACKEND_LABEL:-} arch=$TERMUX_NIX_ARCH"
for f in "$EXPECTED" "$V1_EXPORT" "$V1_FLAKE_TAR" "$PREFIX/nix/bin/termux-nix"; do
  [ -e "$f" ] || { echo "FAIL: falta $f" >&2; exit 1; }
done
[ -d "$CACHE_DIR" ] || { echo "FAIL: falta cache $CACHE_DIR" >&2; exit 1; }

# Servir la cache privada para posibles sustituciones de sl/cierre v4.
( cd "$CACHE_DIR" && exec "$PREFIX/bin/python3" -m http.server "$CACHE_PORT" \
    --bind 127.0.0.1 ) > "$LOGS/cache-server.log" 2>&1 &
CACHE_PID=$!
trap 'kill "$CACHE_PID" 2>/dev/null || true' EXIT
for _i in $(seq 1 100); do
  if "$PREFIX/bin/python3" -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:$CACHE_PORT/nix-cache-info', timeout=2).read()" \
      >/dev/null 2>&1; then break; fi
  sleep 0.2
done

run_cmd import_v1_store 300 bash -c \
  'nix-store --import < "$1" > "$2"' _ "$V1_EXPORT" "$LOGS/v1-import.out"
run_cmd extract_v1_flake 120 bash -c \
  'rm -rf "$1"; mkdir -p "$1"; tar -xzf "$2" -C "$1"' _ \
  "$V1_FLAKE" "$V1_FLAKE_TAR"

cp -p "$REGISTRY" "$HOME/rv4-v4-registry.backup.json"
run_cmd set_v1_registry 60 "$PREFIX/bin/python3" - "$REGISTRY" "$V1_FLAKE" <<'PY'
import json, sys
json.dump({"version": 2, "flakes": [
    {"from": {"type": "indirect", "id": fid},
     "to": {"type": "path", "path": sys.argv[2]}}
    for fid in ("termux", "templates")]},
    open(sys.argv[1], "w"), indent=2)
open(sys.argv[1], "a").write("\n")
PY

rm -f "$ALT_PROFILE" "$ALT_PROFILE"-*-link 2>/dev/null || true
run_cmd create_prev4_canonical_profile 900 nix --extra-experimental-features \
  'nix-command flakes' profile add --profile "$ALT_PROFILE" \
  --option max-jobs 0 --option substituters '' \
  termux#fortune
cp -p "$HOME/rv4-v4-registry.backup.json" "$REGISTRY"

# Propios del bootstrap (nix/libblake3/termux-nix) y todas las semillas v4 del
# perfil, más v4 sl: el perfil alternativo es un perfil real v4 con un elemento
# canónico v1 (`fortune`), de modo que activarlo conserva el prefijo y la
# migración selectiva reemplaza solo fortune mientras sl/python siguen v4.
mapfile -t own_paths < <("$PREFIX/bin/python3" - "$PROFILE" <<'PY'
import json, os, subprocess, sys
proc = subprocess.run(["nix", "profile", "list", "--profile", sys.argv[1],
                        "--json"], capture_output=True, text=True)
assert proc.returncode == 0, proc.stderr
own = []
for name, el in sorted(json.loads(proc.stdout)["elements"].items()):
    if el.get("attrPath"):
        continue
    for path in el.get("storePaths") or []:
        meta = os.path.join(path, "nix-support", "termux-meta")
        pkg = ""
        try:
            for line in open(meta, encoding="utf-8", errors="replace"):
                if line.startswith("pkg="):
                    pkg = line.strip().split("=", 1)[1]
                    break
        except OSError:
            pass
        if pkg in ("nix", "libblake3", "termux-nix") and path not in own:
            own.append(path)
assert len(own) == 3, own
for path in own:
    print(path)
PY
)
[ ${#own_paths[@]} -eq 3 ] || { bad "own_paths_before_migration (${#own_paths[@]} encontrados)"; exit 1; }
run_cmd add_own_paths_to_mixed_profile 600 nix --extra-experimental-features \
  'nix-command flakes' profile add --profile "$ALT_PROFILE" \
  --option max-jobs 0 --option substituters '' "${own_paths[@]}"
mapfile -t profile_installables < <("$PREFIX/bin/python3" - "$EXPECTED" <<'PY'
import json, sys
exp = json.load(open(sys.argv[1], encoding="utf-8"))
for attr in exp["profileSeeds"]:
    print("termux#" + attr)
PY
)
run_cmd add_v4_seeds_to_mixed_profile 1800 nix --extra-experimental-features \
  'nix-command flakes' profile add --profile "$ALT_PROFILE" \
  --option max-jobs 0 --option substituters "http://127.0.0.1:$CACHE_PORT" \
  --option require-sigs true -- "${profile_installables[@]}" termux#sl

# Comprobar perfil mixto inicial (v1 canónico fortune + v4) y su identidad.
run_cmd verify_mixed_profile_before_migration 120 "$PREFIX/bin/python3" - \
  "$ALT_PROFILE" "$EXPECTED" "$V1_FLAKE" <<'PY'
import json, subprocess, sys
profile, expected_path, v1_flake = sys.argv[1:4]
expected = json.load(open(expected_path, encoding="utf-8"))
v1 = json.load(open(v1_flake + "/catalog.json", encoding="utf-8"))
proc = subprocess.run(["nix", "profile", "list", "--profile", profile,
                        "--json"], capture_output=True, text=True)
assert proc.returncode == 0, proc.stderr
elements = json.loads(proc.stdout)["elements"]
by_attr = {}
own = []
for name, el in elements.items():
    ap = el.get("attrPath") or ""
    if ap.startswith("packages." + expected["system"] + "."):
        by_attr[ap.rsplit(".", 1)[-1]] = el
    else:
        own.append(name)
fortune = by_attr.get("fortune")
assert fortune is not None, sorted(by_attr)[:10]
assert fortune.get("originalUrl") in ("flake:termux", "termux"), fortune
assert fortune["storePaths"] == [v1["packages"]["fortune"]["outPath"]], fortune
assert fortune["storePaths"] != [expected["packages"]["fortune"]["outPath"]], (
    "fortune v1 no difiere de v4")
for attr in ("sl", "python"):
    assert by_attr[attr]["storePaths"] == [expected["packages"][attr]["outPath"]], (attr, by_attr[attr])
for attr in expected["profileSeeds"]:
    assert attr in by_attr, f"falta semilla v4 {attr} en perfil mixto"
assert len(own) == 3, own
print("perfil mixto v1/v4 OK:", len(by_attr), "attrs; own=", len(own))
PY

# Activar la generación pre-v4 del perfil alternativo para que el estado de
# activación del prefijo corresponda al perfil que se va a migrar (igual que
# en una instalación real, donde perfil y activación son coherentes).
alt_gen=$(readlink "$ALT_PROFILE" 2>/dev/null || true)
alt_hops=0
while [ -n "$alt_gen" ] && [ -L "$alt_gen" ]; do
  alt_hops=$((alt_hops + 1))
  [ "$alt_hops" -le 40 ] || { alt_gen=''; break; }
  alt_target=$(readlink "$alt_gen") || { alt_gen=''; break; }
  case "$alt_target" in
    /*) alt_gen=$alt_target ;;
    *) alt_gen="$(dirname "$alt_gen")/$alt_target" ;;
  esac
done
# readlink sin canonicalizar conserva la ruta lógica /data/data/... que usa
# profile_current_path() en termux-nix (no /data/com.termux/...).
if [ -n "$alt_gen" ] && [ ! -L "$alt_gen" ] && [ ! -e "$alt_gen" ] \
    && [ -L "$ALT_PROFILE" ]; then
  alt_gen=$(readlink "$ALT_PROFILE")
fi
[ -n "$alt_gen" ] || { bad "alt_profile_generation"; exit 1; }
run_cmd activate_prev4_profile 900 env TERMUX_NIX_PROFILE="$ALT_PROFILE" \
  "$PREFIX/bin/termux-nix" activate --generation "$alt_gen" \
  --on-collision keep

# Dry-run explícito: solo hello/bzip2/readline/sl. sl ya es v4 y se conserva.
timeout -k 15 300 env TERMUX_NIX_PROFILE="$ALT_PROFILE" \
  "$PREFIX/bin/termux-nix" migrate-profile --dry-run --json \
  --target-recipe-version 4 --package fortune --package python \
  --package sl \
  > "$HOME/rv4-migration-plan.json" 2> "$LOGS/migrate_dry_run.log"
dry_rc=$?
if [ "$dry_rc" -eq 0 ]; then
  ok "migrate_dry_run"; record migrate_dry_run 0 "dry-run"
else
  bad "migrate_dry_run (rc=$dry_rc)"; record migrate_dry_run "$dry_rc" "dry-run"
  tail -n 60 "$LOGS/migrate_dry_run.log" 2>/dev/null || true
fi
run_cmd verify_migration_plan 120 "$PREFIX/bin/python3" - \
  "$HOME/rv4-migration-plan.json" "$EXPECTED" "$V1_FLAKE" <<'PY'
import json, sys
plan = json.load(open(sys.argv[1], encoding="utf-8"))
expected = json.load(open(sys.argv[2], encoding="utf-8"))
v1 = json.load(open(sys.argv[3] + "/catalog.json", encoding="utf-8"))
assert plan["ok"] is True, plan.get("errors")
assert plan["changed"] is True
assert plan["target"]["policy"] == "explicit-packages", plan["target"]
assert plan["target"]["effectiveRecipeVersion"] == 4, plan["target"]
assert set(plan["target"]["selectedPackages"]) == {
    "fortune", "python", "sl"}, plan["target"]
assert plan["counts"]["canonical_migrated"] == 1, plan["counts"]
assert plan["counts"]["legacy_migrated"] == 0, plan["counts"]
assert plan["actions"]["add_installables"] == [
    "termux#fortune"], plan["actions"]
assert plan["actions"]["remove_elements"] == ["fortune"], plan["actions"]
by_attr = {m["attr"]: m for m in plan["migrations"]}
m = by_attr["fortune"]
assert m["action"] == "replace-canonical", m
assert m["oldElements"][0]["kind"] == "canonical-flake", m
assert m["oldElements"][0]["storePaths"] == [
    v1["packages"]["fortune"]["outPath"]], m
assert m["target"]["outPath"] == expected["packages"]["fortune"]["outPath"], m
assert m["target"]["drvPath"] == expected["packages"]["fortune"]["drvPath"], m
assert m["target"]["publishedDrvPath"] == \
    expected["packages"]["fortune"]["publishedDrvPath"], m
assert m["target"]["recipeVersion"] == 4, m
assert by_attr["sl"]["action"] == "keep", by_attr["sl"]
assert by_attr["python"]["action"] == "keep", by_attr["python"]
print("plan de migración verificado: 1 reemplazo v1->v4 + 2 v4 conservados")
PY

# Aplicar migración generacional real.
timeout -k 15 1800 env TERMUX_NIX_PROFILE="$ALT_PROFILE" \
  "$PREFIX/bin/termux-nix" migrate-profile --json \
  --target-recipe-version 4 --package fortune --package python \
  --package sl \
  > "$HOME/rv4-migration-result.json" 2> "$LOGS/migrate_apply.log"
apply_rc=$?
if [ "$apply_rc" -eq 0 ]; then
  ok "migrate_apply"; record migrate_apply 0 "applied"
else
  bad "migrate_apply (rc=$apply_rc)"; record migrate_apply "$apply_rc" "applied"
  tail -n 80 "$LOGS/migrate_apply.log" 2>/dev/null || true
fi

run_cmd verify_profile_migrated_to_v4 180 "$PREFIX/bin/python3" - \
  "$ALT_PROFILE" "$EXPECTED" "$V1_FLAKE" <<'PY'
import json, os, subprocess, sys
profile, expected_path, v1_flake = sys.argv[1:4]
expected = json.load(open(expected_path, encoding="utf-8"))
v1 = json.load(open(v1_flake + "/catalog.json", encoding="utf-8"))
proc = subprocess.run(["nix", "profile", "list", "--profile", profile,
                        "--json"], capture_output=True, text=True)
assert proc.returncode == 0, proc.stderr
elements = json.loads(proc.stdout)["elements"]
by_attr = {}
for name, el in elements.items():
    ap = el.get("attrPath") or ""
    if ap.startswith("packages." + expected["system"] + "."):
        by_attr[ap.rsplit(".", 1)[-1]] = el
for attr in ("fortune", "sl", "python"):
    el = by_attr.get(attr)
    assert el is not None, f"falta {attr}"
    assert el.get("originalUrl") in ("flake:termux", "termux"), el
    assert el["storePaths"] == [expected["packages"][attr]["outPath"]], (
        attr, el["storePaths"], expected["packages"][attr]["outPath"])
    assert el["storePaths"] != [v1["packages"].get(attr, {}).get("outPath")], attr
    out = el["storePaths"][0]
    assert out.startswith("/data/data/com.termux/files/usr/nix/store/"), out
    assert os.path.isdir(out), out
for attr in expected["profileSeeds"]:
    assert attr in by_attr, f"falta {attr} tras migrar"
print("perfil migrado a v4 OK:", len(by_attr), "attrs")
PY

# Localizar el respaldo de la migración y verificar identidad/estructura.
bak=$(ls -1dt "$PREFIX/nix/var/lib/termux-nix/profile-migrations"/* 2>/dev/null | head -1)
[ -n "$bak" ] && [ -d "$bak" ] || { bad "backup_dir_present"; exit 1; }
ok "backup_dir_present"
record backup_dir_present 0 "$bak"
run_cmd verify_backup_state_complete 60 "$PREFIX/bin/python3" - "$bak" <<'PY'
import sys
from pathlib import Path
bak = Path(sys.argv[1])
state = (bak / "state.tsv").read_text(encoding="utf-8")
need = ["/nix/etc/current", "/nix/etc/catalog.tsv", "/nix/etc/catalog.tsv.sig",
        "/nix/etc/termux-flake", "/nix/etc/flake-registry.json",
        "/nix/etc/nix.conf", "/nix/etc/recipe-v4-toolchain.json",
        "/nix/etc/recipe-v4-toolchain-seed.json",
        "/nix/var/lib/termux-nix/activation.current"]
for item in need:
    assert item in state, f"falta {item} en state.tsv"
assert (bak / "profile.target.before").is_file()
assert (bak / "phases.tsv").is_file()
phases = (bak / "phases.tsv").read_text(encoding="utf-8")
assert "committed" in phases, phases
print("respaldo completo OK, fases:", len(phases.splitlines()))
PY

# Simular mutación posterior de configuración de caché para demostrar rollback.
cp -p "$CONF/nix.conf" "$HOME/rv4-nix.conf.before-rollback"
printf '\n# mutacion-ajena-tras-migracion\n' >> "$CONF/nix.conf"
run_cmd migrate_rollback 1200 env TERMUX_NIX_PROFILE="$ALT_PROFILE" \
  "$PREFIX/bin/termux-nix" migrate-profile --rollback "$bak" --json
run_cmd verify_rollback_restored_prev4 180 "$PREFIX/bin/python3" - \
  "$ALT_PROFILE" "$EXPECTED" "$V1_FLAKE" "$CONF/nix.conf" \
  "$HOME/rv4-nix.conf.before-rollback" <<'PY'
import json, os, subprocess, sys
profile, expected_path, v1_flake, conf, before = sys.argv[1:6]
expected = json.load(open(expected_path, encoding="utf-8"))
v1 = json.load(open(v1_flake + "/catalog.json", encoding="utf-8"))
proc = subprocess.run(["nix", "profile", "list", "--profile", profile,
                        "--json"], capture_output=True, text=True)
assert proc.returncode == 0, proc.stderr
elements = json.loads(proc.stdout)["elements"]
by_attr = {}
for name, el in elements.items():
    ap = el.get("attrPath") or ""
    if ap.startswith("packages." + expected["system"] + "."):
        by_attr[ap.rsplit(".", 1)[-1]] = el
assert by_attr["fortune"]["storePaths"] == [
    v1["packages"]["fortune"]["outPath"]], by_attr["fortune"]
for attr in ("sl", "python"):
    assert by_attr[attr]["storePaths"] == [
        expected["packages"][attr]["outPath"]], (attr, by_attr[attr])
for attr in expected["profileSeeds"]:
    assert attr in by_attr, f"falta {attr} tras rollback"
assert open(conf).read() == open(before).read(), "nix.conf no restaurado"
assert "# mutacion-ajena-tras-migracion" not in open(conf).read()
print("rollback OK: perfil pre-v4 y metadatos restaurados")
PY

# Rollback repetido: idempotente.
run_cmd migrate_rollback_repeat 1200 env TERMUX_NIX_PROFILE="$ALT_PROFILE" \
  "$PREFIX/bin/termux-nix" migrate-profile --rollback "$bak" --json
run_cmd verify_rollback_repeated 180 "$PREFIX/bin/python3" - \
  "$ALT_PROFILE" "$V1_FLAKE" "$EXPECTED" <<'PY'
import json, subprocess, sys
profile, v1_flake, expected_path = sys.argv[1:4]
v1 = json.load(open(v1_flake + "/catalog.json", encoding="utf-8"))
expected = json.load(open(expected_path, encoding="utf-8"))
proc = subprocess.run(["nix", "profile", "list", "--profile", profile,
                        "--json"], capture_output=True, text=True)
assert proc.returncode == 0, proc.stderr
elements = json.loads(proc.stdout)["elements"]
by_attr = {}
for name, el in elements.items():
    ap = el.get("attrPath") or ""
    if ap.startswith("packages."):
        by_attr[ap.rsplit(".", 1)[-1]] = el
assert by_attr["fortune"]["storePaths"] == [
    v1["packages"]["fortune"]["outPath"]], by_attr["fortune"]
for attr in expected["profileSeeds"]:
    assert attr in by_attr, f"falta {attr} en rollback repetido"
print("rollback repetido OK")
PY

"$PREFIX/bin/python3" - "$EVID" "$RESULTS" "$EXPECTED" <<'PY'
import json, os, sys
evid, results_path, expected_path = sys.argv[1], sys.argv[2], sys.argv[3]
rows = []
for line in open(results_path, encoding="utf-8").read().splitlines()[1:]:
    parts = line.split("\t", 2)
    if len(parts) == 3:
        rows.append({"id": parts[0], "rc": int(parts[1]),
                     "detail": parts[2]})
expected = json.load(open(expected_path, encoding="utf-8"))
doc = {
    "schema": 1,
    "test": "recipe-v4-migration-runtime",
    "backend": os.environ.get("RV4_BACKEND_LABEL", ""),
    "arch": expected.get("arch"),
    "system": expected.get("system"),
    "privateOnly": True,
    "published": False,
    "catalogId": expected.get("catalogId"),
    "toolchainId": expected.get("toolchainId"),
    "ok": all(r["rc"] == 0 for r in rows) and bool(rows),
    "failures": [r for r in rows if r["rc"] != 0],
    "results": rows,
}
open(os.path.join(evid, "evidence.json"), "w", encoding="utf-8").write(
    json.dumps(doc, indent=2, sort_keys=True) + "\n")
print("RESULTADO: FAILS=%d PASS=%d" % (
    len(doc["failures"]), len(rows) - len(doc["failures"])))
print("RV4_MIGRATION_SUMMARY_JSON=" + json.dumps({
    "ok": doc["ok"], "backend": doc["backend"],
    "failed": [r["id"] for r in doc["failures"]],
    "passed": len(rows) - len(doc["failures"]),
    "total": len(rows),
}, sort_keys=True, separators=(",", ":")))
sys.exit(0 if doc["ok"] else 1)
PY
