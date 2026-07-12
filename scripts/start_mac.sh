#!/usr/bin/env bash
#
# FinAlly — start the app (macOS / Linux).
#
#   ./scripts/start_mac.sh              # build if needed, start, open the browser
#   ./scripts/start_mac.sh --build      # force a rebuild and recreate the container
#   ./scripts/start_mac.sh --no-browser # don't open a browser
#
# Idempotent: running it twice on a healthy container is a no-op that just
# reprints the URL. The database lives in the `finally-data` volume and is never
# touched by this script.
set -euo pipefail

IMAGE="finally:latest"
CONTAINER="finally"
VOLUME="finally-data"
PORT="${PORT:-8000}"
URL="http://localhost:${PORT}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
ENV_FILE="${ROOT_DIR}/.env"

BUILD=0
OPEN_BROWSER=1

die() { printf '\nERROR: %s\n\n' "$1" >&2; exit 1; }
info() { printf '  %s\n' "$1"; }

usage() {
  cat <<EOF
Usage: $(basename "$0") [--build] [--no-browser]

  --build        Rebuild the image and recreate the container
  --no-browser   Do not open a browser window
EOF
}

for arg in "$@"; do
  case "$arg" in
    --build)      BUILD=1 ;;
    --no-browser) OPEN_BROWSER=0 ;;
    -h|--help)    usage; exit 0 ;;
    *)            usage >&2; die "Unknown option: $arg" ;;
  esac
done

printf '\nFinAlly — AI Trading Workstation\n\n'

# --- Preflight ---------------------------------------------------------------
command -v docker >/dev/null 2>&1 \
  || die "Docker is not installed. Get it at https://docs.docker.com/get-docker/"

docker info >/dev/null 2>&1 \
  || die "Docker is installed but the daemon isn't running. Start Docker Desktop and try again."

if [ ! -f "${ENV_FILE}" ]; then
  die "No .env file found at ${ENV_FILE}
       Create one from the template:

           cp .env.example .env

       Then add your OPENROUTER_API_KEY (needed for the AI chat panel).
       Prices and trading work without any keys — the simulator is the default."
fi

# --- Build (only when missing, or when asked) --------------------------------
if [ "${BUILD}" -eq 1 ] || ! docker image inspect "${IMAGE}" >/dev/null 2>&1; then
  info "Building ${IMAGE} (first build takes a few minutes)..."
  docker build -t "${IMAGE}" "${ROOT_DIR}"
else
  info "Image ${IMAGE} already built (use --build to rebuild)."
fi

# --- Run ---------------------------------------------------------------------
# Exact-match the name: `--filter name=finally` is a substring match and would
# also catch a container called "finally-test".
running="$(docker ps     --quiet --filter "name=^${CONTAINER}$")"
existing="$(docker ps -a --quiet --filter "name=^${CONTAINER}$")"

if [ -n "${running}" ] && [ "${BUILD}" -eq 0 ]; then
  info "Container '${CONTAINER}' is already running."
else
  if [ -n "${existing}" ]; then
    info "Removing the previous '${CONTAINER}' container (the volume is kept)..."
    docker rm --force "${CONTAINER}" >/dev/null
  fi

  info "Starting '${CONTAINER}'..."
  docker run --detach \
    --name "${CONTAINER}" \
    --restart unless-stopped \
    --publish "${PORT}:8000" \
    --volume "${VOLUME}:/app/db" \
    --env-file "${ENV_FILE}" \
    "${IMAGE}" >/dev/null
fi

# --- Wait for health ---------------------------------------------------------
if command -v curl >/dev/null 2>&1; then
  info "Waiting for the backend to come up..."
  ready=0
  for _ in $(seq 1 60); do
    if curl --fail --silent --show-error "${URL}/api/health" >/dev/null 2>&1; then
      ready=1
      break
    fi
    # If the container died on boot, stop waiting and show why.
    if [ -z "$(docker ps --quiet --filter "name=^${CONTAINER}$")" ]; then
      printf '\n'
      docker logs --tail 40 "${CONTAINER}" >&2 || true
      die "The container exited during startup. Logs above."
    fi
    sleep 1
  done
  [ "${ready}" -eq 1 ] || info "Still starting — give it a moment, then reload ${URL}"
fi

printf '\n  FinAlly is running at  %s\n\n' "${URL}"
info "Logs:  docker logs -f ${CONTAINER}"
info "Stop:  ./scripts/stop_mac.sh"
printf '\n'

# --- Browser -----------------------------------------------------------------
if [ "${OPEN_BROWSER}" -eq 1 ]; then
  if command -v open >/dev/null 2>&1; then
    open "${URL}" >/dev/null 2>&1 || true
  elif command -v xdg-open >/dev/null 2>&1; then
    xdg-open "${URL}" >/dev/null 2>&1 || true
  fi
fi
