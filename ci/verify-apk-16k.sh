#!/usr/bin/env bash
# Verifica que una APK de Termux sea compatible con páginas de 16 KiB:
#   - cada lib/**/*.so tiene todos sus segmentos PT_LOAD con p_align >= 0x4000
#     (16 KiB), incluidas x86_64 y arm64-v8a si existen;
#   - el bootstrap embebido en libtermux-bootstrap.so corresponde a
#     2026.02.12-r1 (sha256 del zip embebido, por ABI);
#   - zipalign -c -P 16 4 si zipalign está disponible (con
#     REQUIRE_ZIPALIGN=1 ausente es FAIL; sin él es SKIP honesto, no PASS).
#
# Uso: ci/verify-apk-16k.sh APK
# Variables:
#   VERIFY_APK_EXPECTED_BOOTSTRAP_VERSION  default 2026.02.12-r1
#   VERIFY_APK_BOOTSTRAP_CHECKSUMS         override de pruebas: abi:sha,abi:sha
#   VERIFY_APK_ZIPALIGN / ZIPALIGN         ruta explícita de zipalign
#   REQUIRE_ZIPALIGN=1                     falla si zipalign no está disponible
# Salida: PASS/FAIL/SKIP, "RESULTADO: FAILS=N"; exit code = FAILS.
set -euo pipefail

if [ "$#" -ne 1 ]; then
  echo "Uso: $0 APK" >&2
  exit 2
fi
APK="$1"
if [ ! -f "$APK" ]; then
  echo "ERROR: no existe la APK: $APK" >&2
  exit 2
fi
if [ ! -r "$APK" ]; then
  echo "ERROR: la APK no es legible: $APK" >&2
  exit 2
fi
echo "APK=$APK"
echo "APK_SIZE=$(stat -c %s "$APK" 2>/dev/null || wc -c < "$APK")"
echo "APK_SHA256=$(sha256sum "$APK" | awk '{print $1}')"

python3 - "$APK" <<'PY'
import hashlib
import io
import os
import shutil
import struct
import subprocess
import sys
import zipfile
from pathlib import Path

apk_path = sys.argv[1]
expected_version = os.environ.get(
    "VERIFY_APK_EXPECTED_BOOTSTRAP_VERSION", "2026.02.12-r1")

# sha256 del zip bootstrap embebido en libtermux-bootstrap.so por ABI
# (termux-app commit e2b18af452cd4a67e349e85a2de74b226613717b, paquete
# apt-android-7, bootstrap 2026.02.12-r1).
DEFAULT_CHECKSUMS = {
    "x86_64": "b7fd0f2e3a4de534be3144f9f91acc768630fc463eaf134ab2e64c545e834f7a",
    "arm64-v8a": "ea2aeba8819e517db711f8c32369e89e7c52cee73e07930ff91185e1ab93f4f3",
    "x86": "f5bc0b025b9f3b420b5fcaeefc064f888f5f22a0d6fd7090f4aac0c33eb3555b",
    "armeabi-v7a": "a38f4d3b2f735f83be2bf54eff463e86dc32a3e2f9f861c1557c4378d249c018",
}

checksums = dict(DEFAULT_CHECKSUMS)
override = os.environ.get("VERIFY_APK_BOOTSTRAP_CHECKSUMS", "").strip()
if override:
    checksums = {}
    for item in override.replace("=", ":").split(","):
        item = item.strip()
        if not item:
            continue
        abi, sep, digest = item.partition(":")
        if not sep or not abi or not digest:
            print(f"FAIL: VERIFY_APK_BOOTSTRAP_CHECKSUMS inválido: '{item}'")
            sys.exit(1)
        checksums[abi] = digest.lower()

FAIL = 0


def ok(msg):
    print(f"PASS: {msg}")


def bad(msg):
    global FAIL
    print(f"FAIL: {msg}")
    FAIL += 1


MIN_LOAD_ALIGN = 0x4000  # 16 KiB


def elf_load_aligns(data):
    if len(data) < 52 or data[:4] != b"\x7fELF":
        raise ValueError("no es un ELF (magic inválido)")
    ei_class = data[4]
    ei_data = data[5]
    if ei_class not in (1, 2):
        raise ValueError(f"EI_CLASS no soportado: {ei_class}")
    if ei_data not in (1, 2):
        raise ValueError(f"EI_DATA no soportado: {ei_data}")
    endian = "<" if ei_data == 1 else ">"
    if ei_class == 2:
        if len(data) < 64:
            raise ValueError("ELF64 truncado")
        e_phoff = struct.unpack_from(endian + "Q", data, 32)[0]
        e_phentsize = struct.unpack_from(endian + "H", data, 54)[0]
        e_phnum = struct.unpack_from(endian + "H", data, 56)[0]
        ph_fmt = endian + "IIQQQQQQ"
        ph_size = 56
    else:
        e_phoff = struct.unpack_from(endian + "I", data, 28)[0]
        e_phentsize = struct.unpack_from(endian + "H", data, 42)[0]
        e_phnum = struct.unpack_from(endian + "H", data, 44)[0]
        ph_fmt = endian + "IIIIIIII"
        ph_size = 32
    if e_phnum == 0:
        raise ValueError("ELF sin program headers")
    if e_phentsize < ph_size:
        raise ValueError(f"e_phentsize inválido: {e_phentsize}")
    aligns = []
    for i in range(e_phnum):
        off = e_phoff + i * e_phentsize
        if off + ph_size > len(data):
            raise ValueError(f"program header {i} fuera del fichero")
        fields = struct.unpack_from(ph_fmt, data, off)
        p_type = fields[0]
        p_align = fields[7]
        if p_type == 1:  # PT_LOAD
            aligns.append(p_align)
    if not aligns:
        raise ValueError("ELF sin segmentos PT_LOAD")
    return aligns


def find_embedded_zip(data):
    """Localiza el zip bootstrap embebido al final de .rodata del .so."""
    eocd_sig = b"PK\x05\x06"
    idx = data.rfind(eocd_sig)
    if idx < 0 or idx + 22 > len(data):
        return None
    cd_size = struct.unpack_from("<I", data, idx + 12)[0]
    cd_offset = struct.unpack_from("<I", data, idx + 16)[0]
    comment_len = struct.unpack_from("<H", data, idx + 20)[0]
    zip_end = idx + 22 + comment_len
    if zip_end > len(data):
        return None
    cd_abs = idx - cd_size
    if cd_abs < 0 or cd_abs + 4 > len(data):
        return None
    if data[cd_abs:cd_abs + 4] != b"PK\x01\x02":
        return None
    zip_start = cd_abs - cd_offset
    if zip_start < 0 or zip_start >= zip_end:
        return None
    if data[zip_start:zip_start + 4] != b"PK\x03\x04":
        return None
    return data[zip_start:zip_end]


def version_key(path):
    parts = []
    for chunk in Path(path).parent.name.replace("-", ".").split("."):
        parts.append((0, int(chunk)) if chunk.isdigit() else (1, chunk))
    return tuple(parts)


def find_zipalign():
    explicit = os.environ.get("VERIFY_APK_ZIPALIGN") or os.environ.get("ZIPALIGN")
    if explicit:
        if os.path.isfile(explicit) and os.access(explicit, os.X_OK):
            return explicit, None
        return None, f"ruta explícita de zipalign no ejecutable: {explicit}"
    found = shutil.which("zipalign")
    if found:
        return found, None, None
    sdk = os.environ.get("ANDROID_SDK_ROOT") or os.environ.get("ANDROID_HOME") \
        or "/usr/local/lib/android/sdk"
    candidates = sorted(Path(sdk).glob("build-tools/*/zipalign"), key=version_key)
    for cand in reversed(candidates):
        if cand.is_file() and os.access(cand, os.X_OK):
            return str(cand), None
    return None, None


try:
    zf = zipfile.ZipFile(apk_path)
except Exception as exc:
    print(f"FAIL: la APK no es un zip válido: {exc}")
    print("RESULTADO: FAILS=1")
    sys.exit(1)

names = set(zf.namelist())
so_entries = sorted(
    n for n in names
    if n.startswith("lib/") and n.endswith(".so") and not n.endswith("/")
)
if not so_entries:
    bad("la APK no contiene lib/**/*.so (no se puede verificar alineación 16 KiB)")

by_abi = {}
for name in so_entries:
    parts = name.split("/")
    if len(parts) < 3:
        bad(f"entrada .so con ruta inesperada: {name}")
        continue
    by_abi.setdefault(parts[1], []).append(name)

if so_entries and "x86_64" not in by_abi and "arm64-v8a" not in by_abi:
    bad(f"la APK no contiene ABI 64-bit esperada (x86_64/arm64-v8a); ABIs: {sorted(by_abi)}")

for abi in sorted(by_abi):
    entries = by_abi[abi]
    min_align = None
    abi_failed = False
    for name in entries:
        try:
            data = zf.read(name)
        except Exception as exc:
            bad(f"{name}: no se pudo leer del APK: {exc}")
            abi_failed = True
            continue
        try:
            aligns = elf_load_aligns(data)
        except Exception as exc:
            bad(f"{name}: ELF inválido: {exc}")
            abi_failed = True
            continue
        low = [a for a in aligns if a < MIN_LOAD_ALIGN]
        if low:
            bad(f"{name}: PT_LOAD con p_align={min(low):#x} < 0x4000 (16 KiB); "
                f"todos los aligns={[hex(a) for a in aligns]}")
            abi_failed = True
        if min_align is None or min(aligns) < min_align:
            min_align = min(aligns)
    if not abi_failed:
        ok(f"ELF LOAD >= 16 KiB en lib/{abi} ({len(entries)} .so, "
           f"align mínimo {min_align:#x})")

# Bootstrap embebido (2026.02.12-r1): fail-closed si falta o no coincide.
for abi in sorted(by_abi):
    boot_name = f"lib/{abi}/libtermux-bootstrap.so"
    if boot_name not in names:
        bad(f"falta {boot_name}: no se puede verificar el bootstrap {expected_version}")
        continue
    data = zf.read(boot_name)
    blob = find_embedded_zip(data)
    if blob is None or not blob:
        bad(f"{boot_name}: no se pudo detectar el zip bootstrap embebido "
            f"(sin PASS para bootstrap {expected_version})")
        continue
    digest = hashlib.sha256(blob).hexdigest()
    expected = checksums.get(abi)
    if not expected:
        bad(f"{boot_name}: sin checksum esperado para ABI {abi}; no se declara PASS")
        continue
    if digest != expected:
        bad(f"{boot_name}: bootstrap embebido no coincide con {expected_version} "
            f"(esperado={expected} real={digest})")
    else:
        ok(f"bootstrap embebido {abi} = {expected_version} (sha256 {digest})")

zipalign, zerr = find_zipalign()
if zerr:
    bad(zerr)
elif zipalign is None:
    if os.environ.get("REQUIRE_ZIPALIGN", "0") == "1":
        bad("zipalign no disponible y REQUIRE_ZIPALIGN=1; no se pudo comprobar -c -P 16 4")
    else:
        print("SKIP: zipalign no disponible; no se comprueba alineación ZIP (-c -P 16 4)")
else:
    proc = subprocess.run(
        [zipalign, "-c", "-P", "16", "4", apk_path],
        capture_output=True, text=True)
    if proc.returncode == 0:
        ok("zipalign -c -P 16 4")
    else:
        detail = (proc.stdout + proc.stderr).strip().replace("\n", " | ")
        bad(f"zipalign -c -P 16 4 falló (rc={proc.returncode}): {detail}")

print(f"RESULTADO: FAILS={FAIL}")
sys.exit(FAIL if FAIL < 126 else 125)
PY
