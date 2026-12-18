#!/usr/bin/env bash
# Construye una APK debug de Termux compatible con páginas de 16 KiB desde
# termux/termux-app en un commit pineado (NDK 29, compileSdk 36).
#
# Solo CI: no ejecutar builds Android en local (requiere CI=true o
# TERMUX_16K_ALLOW_LOCAL=1 explícito). El commit debe ser un SHA completo de
# 40 hex; no se usa master dinámico.
#
# Uso: ci/build-termux-16k-apk.sh [OUT_APK]
# Variables:
#   TERMUX_APP_COMMIT   SHA40 de termux/termux-app (default: PINNED_COMMIT)
#   TERMUX_APP_REPO     URL base del repo (default termux/termux-app)
#   OUT_APK             ruta de salida si no se pasa como argumento
#   ANDROID_SDK_ROOT    SDK de Android (default /usr/local/lib/android/sdk)
#   GITHUB_OUTPUT       si existe, escribe apk/sha256/version/commit
set -euo pipefail

PINNED_COMMIT="e2b18af452cd4a67e349e85a2de74b226613717b"
EXPECTED_BOOTSTRAP_VERSION="2026.02.12-r1"
NDK_VERSION="29.0.14206865"
COMPILE_SDK="36"
BUILD_TOOLS="36.0.0"

TERMUX_APP_REPO="${TERMUX_APP_REPO:-https://github.com/termux/termux-app}"
TERMUX_APP_COMMIT="${TERMUX_APP_COMMIT:-$PINNED_COMMIT}"
OUT_APK="${1:-${OUT_APK:-${RUNNER_TEMP:-/tmp}/termux-master.apk}}"

if [ "${CI:-}" != "true" ] && [ "${TERMUX_16K_ALLOW_LOCAL:-0}" != "1" ]; then
  echo "ERROR: ci/build-termux-16k-apk.sh está pensado para GitHub Actions (CI=true)." >&2
  echo "       No se ejecuta gradle ni builds Android en local; usa TERMUX_16K_ALLOW_LOCAL=1 solo si es imprescindible." >&2
  exit 2
fi

if ! printf '%s' "$TERMUX_APP_COMMIT" | grep -Eq '^[0-9a-f]{40}$'; then
  echo "ERROR: TERMUX_APP_COMMIT debe ser un SHA completo de 40 hex minúsculas; recibido '$TERMUX_APP_COMMIT'" >&2
  exit 2
fi

SDK="${ANDROID_SDK_ROOT:-${ANDROID_HOME:-/usr/local/lib/android/sdk}}"
if [ ! -d "$SDK" ]; then
  echo "ERROR: SDK de Android no encontrado en '$SDK' (define ANDROID_SDK_ROOT)" >&2
  exit 1
fi
export ANDROID_SDK_ROOT="$SDK"
export ANDROID_HOME="$SDK"

SDKMANAGER="$(ls "$SDK"/cmdline-tools/*/bin/sdkmanager 2>/dev/null | sort -V | tail -n 1 || true)"
if [ -z "$SDKMANAGER" ] || [ ! -x "$SDKMANAGER" ]; then
  echo "ERROR: no se encontró sdkmanager bajo '$SDK/cmdline-tools/*/bin/sdkmanager'" >&2
  exit 1
fi

echo "== Instalando plataforma/NDK para Termux 16 KiB (compileSdk=$COMPILE_SDK ndk=$NDK_VERSION)"
yes | timeout 300 "$SDKMANAGER" --licenses >/dev/null 2>&1 || true
timeout 1800 "$SDKMANAGER" --install \
  "platforms;android-$COMPILE_SDK" \
  "build-tools;$BUILD_TOOLS" \
  "ndk;$NDK_VERSION" \
  "platform-tools"
if [ ! -f "$SDK/ndk/$NDK_VERSION/source.properties" ]; then
  echo "ERROR: el NDK $NDK_VERSION no quedó instalado en '$SDK/ndk/$NDK_VERSION'" >&2
  exit 1
fi
ZIPALIGN="$SDK/build-tools/$BUILD_TOOLS/zipalign"
if [ ! -x "$ZIPALIGN" ]; then
  echo "ERROR: falta zipalign de build-tools $BUILD_TOOLS en '$ZIPALIGN'" >&2
  exit 1
fi

WORK_BASE="${RUNNER_TEMP:-/tmp}"
WORK_DIR="$(mktemp -d "$WORK_BASE/termux-app-$TERMUX_APP_COMMIT.XXXXXX")"
cleanup() {
  case "$WORK_DIR" in
    "$WORK_BASE"/termux-app-*) rm -rf "$WORK_DIR" ;;
  esac
}
trap cleanup EXIT

TARBALL="$WORK_DIR/termux-app-$TERMUX_APP_COMMIT.tar.gz"
SRC="$WORK_DIR/termux-app-$TERMUX_APP_COMMIT"
echo "== Descargando termux/termux-app commit $TERMUX_APP_COMMIT (tarball pineado)"
curl -fsSL --retry 3 --connect-timeout 15 -o "$TARBALL" \
  "$TERMUX_APP_REPO/archive/$TERMUX_APP_COMMIT.tar.gz"
tar -xzf "$TARBALL" -C "$WORK_DIR"
if [ ! -f "$SRC/gradlew" ] || [ ! -f "$SRC/gradle.properties" ]; then
  echo "ERROR: el tarball del commit $TERMUX_APP_COMMIT no contiene gradlew/gradle.properties" >&2
  exit 1
fi
if ! grep -Eq "^ndkVersion=$NDK_VERSION$" "$SRC/gradle.properties"; then
  echo "ERROR: gradle.properties del commit no fija ndkVersion=$NDK_VERSION; no se continúa a ciegas" >&2
  grep -E 'ndkVersion|compileSdkVersion' "$SRC/gradle.properties" >&2 || true
  exit 1
fi
printf 'sdk.dir=%s\n' "$SDK" > "$SRC/local.properties"

VERSION="$(sed -n 's/^[[:space:]]*versionName[[:space:]]*"\([^"]*\)".*/\1/p' \
  "$SRC/app/build.gradle" | head -n 1)"
VERSION="${VERSION:-unknown}"

echo "== Compilando :app:assembleDebug (commit=$TERMUX_APP_COMMIT version=$VERSION)"
export TERMUX_PACKAGE_VARIANT="${TERMUX_PACKAGE_VARIANT:-apt-android-7}"
export TERMUX_SPLIT_APKS_FOR_DEBUG_BUILDS="${TERMUX_SPLIT_APKS_FOR_DEBUG_BUILDS:-1}"
(
  cd "$SRC"
  timeout 3000 ./gradlew --no-daemon --console=plain :app:assembleDebug
)

DEBUG_DIR="$SRC/app/build/outputs/apk/debug"
APK=""
for cand in "$DEBUG_DIR"/*x86_64.apk; do
  if [ -f "$cand" ]; then
    APK="$cand"
    break
  fi
done
if [ -z "$APK" ]; then
  for cand in "$DEBUG_DIR"/*universal.apk; do
    if [ -f "$cand" ]; then
      APK="$cand"
      break
    fi
  done
fi
if [ -z "$APK" ]; then
  echo "ERROR: no se encontró APK debug x86_64 ni universal en '$DEBUG_DIR'" >&2
  ls -la "$DEBUG_DIR" >&2 || true
  exit 1
fi

mkdir -p "$(dirname "$OUT_APK")"
cp -f "$APK" "$OUT_APK"
SHA256="$(sha256sum "$OUT_APK" | awk '{print $1}')"
SIZE="$(stat -c %s "$OUT_APK" 2>/dev/null || wc -c < "$OUT_APK")"

echo "== APK Termux 16 KiB construida"
echo "APK=$OUT_APK"
echo "APK_SIZE=$SIZE"
echo "APK_SHA256=$SHA256"
echo "APK_VERSION=$VERSION"
echo "TERMUX_APP_COMMIT=$TERMUX_APP_COMMIT"
echo "EXPECTED_BOOTSTRAP_VERSION=$EXPECTED_BOOTSTRAP_VERSION"
if [ -n "${GITHUB_OUTPUT:-}" ]; then
  {
    echo "apk=$OUT_APK"
    echo "apk_sha256=$SHA256"
    echo "apk_version=$VERSION"
    echo "termux_app_commit=$TERMUX_APP_COMMIT"
  } >> "$GITHUB_OUTPUT"
fi
