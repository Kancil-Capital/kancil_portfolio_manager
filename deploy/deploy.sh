#!/usr/bin/env bash
# Deploys one commit on the server: deploy.sh <full commit SHA>
#
# GitHub Actions runs this over SSH. Its key is locked to this script (see
# docs/deployment.md), so the SHA arrives in SSH_ORIGINAL_COMMAND and is untrusted.
set -euo pipefail

# In a function so bash reads the whole script before git replaces the file
main() {
  local sha="${SSH_ORIGINAL_COMMAND:-${1:-}}"
  [[ "$sha" =~ ^[0-9a-f]{40}$ ]] || { echo "Expected a full commit SHA" >&2; exit 2; }
  cd /opt/kancil

  exec 9>/tmp/kancil-deploy.lock
  flock -w 900 9 || { echo "Another deploy is still running" >&2; exit 1; }

  git fetch --quiet origin
  if ! git merge-base --is-ancestor "$sha" "${DEPLOY_BRANCH:-origin/main}"; then
    echo "$sha is not on ${DEPLOY_BRANCH:-origin/main}" >&2
    exit 1
  fi
  git checkout --quiet --detach "$sha"

  # One at a time: building both together needs more memory than a small server has
  docker compose build backend
  docker compose build frontend
  # Waits for the backend health check, and fails the deploy if it never passes
  docker compose up --detach --wait --wait-timeout 300 --remove-orphans
  # Caddy doesn't notice an edited Caddyfile by itself
  docker compose up --detach --force-recreate --no-deps caddy
  docker image prune --force >/dev/null
  # Each build leaves cache behind; keep enough that unchanged layers still build fast
  docker builder prune --force --max-used-space 8gb >/dev/null
  echo "Deployed $sha"
}

main "$@"
exit
