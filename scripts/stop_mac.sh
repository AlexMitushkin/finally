#!/usr/bin/env bash
#
# FinAlly — stop the app (macOS / Linux).
#
#   ./scripts/stop_mac.sh
#
# Stops and removes the container. The `finally-data` volume — your portfolio,
# trades and chat history — is deliberately NOT removed, so restarting picks up
# exactly where you left off.
#
# To wipe the database:  docker volume rm finally-data
#
# Idempotent: safe to run when nothing is running.
set -euo pipefail

CONTAINER="finally"
VOLUME="finally-data"

die() { printf '\nERROR: %s\n\n' "$1" >&2; exit 1; }
info() { printf '  %s\n' "$1"; }

printf '\nFinAlly — stopping\n\n'

command -v docker >/dev/null 2>&1 \
  || die "Docker is not installed, so there is nothing to stop."

docker info >/dev/null 2>&1 \
  || die "Docker is installed but the daemon isn't running — nothing to stop."

existing="$(docker ps -a --quiet --filter "name=^${CONTAINER}$")"

if [ -z "${existing}" ]; then
  info "No '${CONTAINER}' container found — nothing to do."
else
  # `rm --force` also stops it, but stopping first lets the app shut down
  # cleanly (cancel the snapshot task, stop the market data source).
  if [ -n "$(docker ps --quiet --filter "name=^${CONTAINER}$")" ]; then
    info "Stopping '${CONTAINER}'..."
    docker stop "${CONTAINER}" >/dev/null
  fi
  info "Removing the container..."
  docker rm "${CONTAINER}" >/dev/null
  info "Stopped."
fi

printf '\n  Your data is safe in the '"'"'%s'"'"' volume.\n' "${VOLUME}"
info "Restart with: ./scripts/start_mac.sh"
printf '\n'
