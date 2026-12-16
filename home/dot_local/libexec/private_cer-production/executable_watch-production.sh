#!/usr/bin/env bash

set -Eeuo pipefail
umask 077

readonly SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
readonly BRANCH="${CER_PRODUCTION_BRANCH:-production}"
readonly REPOSITORY="${CER_GIT_REPOSITORY:-git@github.com:Carolina-Elite-Roofing/backend.git}"
readonly IMAGE_REPOSITORY="${CER_IMAGE_REPOSITORY:-ghcr.io/carolina-elite-roofing/backend}"
readonly GHCR_USERNAME="${CER_GHCR_USERNAME:-}"
readonly STATE_DIR="${XDG_STATE_HOME:-${HOME:?}/.local/state}/cer-production"
readonly IO_DIR="${CER_IO_DIR:-${HOME:?}/.local/share/cer-production/io}"
readonly DEPLOYED_REVISION_FILE="$STATE_DIR/deployed-revision"
readonly DEPLOYED_IMAGE_FILE="$STATE_DIR/deployed-image"
readonly FAILED_REVISION_FILE="$STATE_DIR/failed-revision"
readonly DEPLOYING_FILE="$STATE_DIR/deploying"
readonly RELEASES_DIR="$STATE_DIR/releases"
readonly PENDING_DUMPS_DIR="$STATE_DIR/dumps/pending"
readonly VERIFIED_DUMPS_DIR="$STATE_DIR/dumps/verified"
readonly CREDENTIAL_DIR="${CREDENTIALS_DIRECTORY:-}"
readonly APPLICATION_ENV_FILE="$CREDENTIAL_DIR/application.env"
readonly DATABASE_ENV_FILE="$CREDENTIAL_DIR/database.env"
readonly GIT_DEPLOY_KEY_FILE="$CREDENTIAL_DIR/git-deploy-key"
readonly GHCR_TOKEN_FILE="$CREDENTIAL_DIR/ghcr-token"
readonly KNOWN_HOSTS_FILE="${CER_GIT_KNOWN_HOSTS:-${HOME:?}/.ssh/known_hosts}"

fail() {
  echo "$*" >&2
  exit 1
}

read_integer() {
  local value="${!2:-$3}"
  [[ "$value" =~ ^[0-9]{1,6}$ ]] \
    || fail "$2 must be a whole number of at most six digits; got '$value'."
  value=$((10#$value))
  ((value >= $4)) || fail "$2 must be at least $4; got $value."
  printf -v "$1" '%d' "$value"
}

read_integer HEALTH_CHECK_ATTEMPTS CER_HEALTH_CHECK_ATTEMPTS 30 1
read_integer HEALTH_CHECK_INTERVAL_SECONDS CER_HEALTH_CHECK_INTERVAL_SECONDS 2 0
read_integer HEALTH_CHECK_TIMEOUT_SECONDS CER_HEALTH_CHECK_TIMEOUT_SECONDS 5 1
read_integer PREDEPLOY_DUMP_RETENTION CER_PREDEPLOY_DUMP_RETENTION 3 0
read_integer PENDING_DUMP_RETENTION CER_PENDING_DUMP_RETENTION 5 1
readonly HEALTH_CHECK_ATTEMPTS HEALTH_CHECK_INTERVAL_SECONDS HEALTH_CHECK_TIMEOUT_SECONDS
readonly PREDEPLOY_DUMP_RETENTION PENDING_DUMP_RETENTION

[[ -n "$CREDENTIAL_DIR" ]] || fail "CREDENTIALS_DIRECTORY is not set. Run the watcher through systemd."
[[ -n "$GHCR_USERNAME" ]] || fail "CER_GHCR_USERNAME is required."
[[ -r "$APPLICATION_ENV_FILE" ]] || fail "Missing application.env systemd credential."
[[ -r "$DATABASE_ENV_FILE" ]] || fail "Missing database.env systemd credential."
[[ -r "$GIT_DEPLOY_KEY_FILE" ]] || fail "Missing git-deploy-key systemd credential."
[[ -r "$GHCR_TOKEN_FILE" ]] || fail "Missing ghcr-token systemd credential."
[[ -r "$KNOWN_HOSTS_FILE" ]] || fail "Missing SSH known_hosts file: $KNOWN_HOSTS_FILE"
[[ -x "$SCRIPT_DIR/dump-database.sh" ]] || fail "Missing $SCRIPT_DIR/dump-database.sh."

mkdir -p "$STATE_DIR" "$RELEASES_DIR" "$IO_DIR/mailers" "$PENDING_DUMPS_DIR" "$VERIFIED_DUMPS_DIR"
exec 9>"$STATE_DIR/deploy.lock"
if ! flock -n 9; then
  echo "Another CER production deployment is already running."
  exit 0
fi

docker_config=""
candidate_dir=""
extract_container=""

cleanup() {
  if [[ -n "$extract_container" ]]; then
    docker rm -f "$extract_container" >/dev/null 2>&1 || true
  fi
  if [[ -n "$candidate_dir" && "$candidate_dir" == "$STATE_DIR"/candidate.* ]]; then
    rm -rf -- "$candidate_dir"
  fi
  if [[ -n "$docker_config" && "$docker_config" == "$STATE_DIR"/docker-config.* ]]; then
    rm -rf -- "$docker_config"
  fi
}
trap cleanup EXIT

export CER_APPLICATION_ENV_FILE="$APPLICATION_ENV_FILE"
export CER_DATABASE_ENV_FILE="$DATABASE_ENV_FILE"
export CER_IO_DIR="$IO_DIR"

write_state() {
  printf '%s\n' "$2" >"$1.tmp" && mv "$1.tmp" "$1"
}

write_deploying() {
  write_state "$DEPLOYING_FILE" \
    "$(printf '%s\n%s\n%s\n%s' "$target_revision" "$image_ref" "$predeploy_dump" "$1")"
}

keep_newest_dumps() {
  local directory="$1" keep="$2" index
  local -a dumps
  mapfile -t dumps < <(find "$directory" -maxdepth 1 -type f -name '*.dump' | sort)
  for ((index = 0; index < ${#dumps[@]} - keep; index++)); do
    rm -f -- "${dumps[index]}"
  done
}

resolve_image_digest() {
  docker image inspect \
    --format '{{ range .RepoDigests }}{{ println . }}{{ end }}' \
    "$1" \
    | awk -v prefix="$IMAGE_REPOSITORY@sha256:" 'index($0, prefix) == 1 { print; exit }'
}

image_revision() {
  docker image inspect \
    --format '{{ index .Config.Labels "org.opencontainers.image.revision" }}' \
    "$1"
}

container_status() {
  local listing
  if ! listing="$(docker ps --all --quiet --filter "name=^$1\$")"; then
    echo "docker ps failed for $1." >&2
    return 1
  fi
  if [[ -z "$listing" ]]; then
    printf '%s\n' absent
    return 0
  fi
  if ! docker inspect \
    --format '{{ if .State.Running }}{{ .Config.Image }}{{ else }}stopped{{ end }}' "$1"; then
    echo "docker inspect failed for $1." >&2
    return 1
  fi
}

release_compose() {
  local directory="$1" image="$2"
  shift 2
  CER_IMAGE_REF="$image" docker --config "$docker_config" compose \
    --project-directory "$directory" \
    -p prod \
    -f "$directory/compose.yaml" \
    "$@"
}

http_is_healthy() {
  local attempt
  for ((attempt = 1; attempt <= HEALTH_CHECK_ATTEMPTS; attempt++)); do
    if curl --fail --silent --show-error --output /dev/null \
      --max-time "$HEALTH_CHECK_TIMEOUT_SECONDS" \
      http://127.0.0.1:18000/admin/login/; then
      return 0
    fi
    sleep "$HEALTH_CHECK_INTERVAL_SECONDS"
  done
  return 1
}

previous_release_image() {
  local candidate
  local -a candidates=()
  if [[ -f "$DEPLOYED_IMAGE_FILE" ]]; then
    candidates+=("$(<"$DEPLOYED_IMAGE_FILE")")
  fi
  candidates+=("$(resolve_image_digest "$IMAGE_REPOSITORY:$deployed_revision" || true)")
  for candidate in "${candidates[@]}"; do
    if [[ "$candidate" == "$IMAGE_REPOSITORY@sha256:"* \
      && "$(image_revision "$candidate" 2>/dev/null || true)" == "$deployed_revision" ]]; then
      printf '%s\n' "$candidate"
      return 0
    fi
  done
  return 1
}

roll_back_failed_release() {
  local failed_image="$image_ref" api_status worker_status
  api_status="$(container_status cer-prod-api)" || return 2
  worker_status="$(container_status cer-prod-worker)" || return 2

  runs_other_release() {
    [[ "$1" != absent && "$1" != stopped && "$1" != "$failed_image" ]]
  }
  if runs_other_release "$api_status" && runs_other_release "$worker_status"; then
    echo "The running backend and worker are not the failed release; leaving them as they are." >&2
    return 0
  fi

  local previous_dir="$RELEASES_DIR/$deployed_revision"
  local previous_image=""
  if [[ -n "$deployed_revision" && -f "$previous_dir/compose.yaml" ]] \
    && previous_image="$(previous_release_image)"; then
    echo "Restarting previous release $deployed_revision..." >&2
    if release_compose "$previous_dir" "$previous_image" up -d --no-build backend worker \
      && http_is_healthy; then
      echo "Previous release $deployed_revision is running and passed the HTTP health check." >&2
    else
      echo "Previous release $deployed_revision did not pass the HTTP health check." >&2
    fi
    return 0
  fi

  if [[ -z "$deployed_revision" ]]; then
    echo "No previous release to restart." >&2
  else
    echo "Cannot restart previous release $deployed_revision: its release files are missing or no local image carries its revision label." >&2
  fi
  local container status
  for container in cer-prod-api cer-prod-worker; do
    status="$api_status"
    [[ "$container" == cer-prod-api ]] || status="$worker_status"
    if [[ -n "$failed_image" && "$status" == "$failed_image" ]]; then
      echo "Removing $container, which runs the failed release." >&2
      docker rm --force "$container" >/dev/null || echo "Could not remove $container." >&2
    fi
  done
  if runs_other_release "$api_status"; then
    echo "cer-prod-api still runs $api_status." >&2
  else
    echo "Production has no API until an operator starts a release." >&2
  fi
  return 0
}

deployment_failed() {
  echo "$1" >&2
  local rollback_status=0
  roll_back_failed_release || rollback_status=$?
  if [[ -n "$predeploy_dump" ]]; then
    echo "Kept the pre-migrate database dump: $predeploy_dump" >&2
  fi
  if ((rollback_status != 0)); then
    fail "Could not tell which release cer-prod-api and cer-prod-worker are running;" \
      "kept $DEPLOYING_FILE so the next run decides again." \
      "The deployment of $target_revision is not resolved."
  fi
  if write_state "$FAILED_REVISION_FILE" "$target_revision"; then
    rm -f -- "$DEPLOYING_FILE"
  else
    echo "Could not record $FAILED_REVISION_FILE; the next run will roll back again." >&2
  fi
  fail "CER production deployment of $target_revision failed; deployed-revision is unchanged."
}

record_verified_release() {
  write_state "$DEPLOYED_IMAGE_FILE" "$image_ref"
  write_state "$DEPLOYED_REVISION_FILE" "$target_revision"
  ln -sfn "$RELEASES_DIR/$target_revision" "$STATE_DIR/current"
  rm -f -- "$FAILED_REVISION_FILE"
  if [[ -n "$predeploy_dump" && -f "$predeploy_dump" ]]; then
    mv -- "$predeploy_dump" "$VERIFIED_DUMPS_DIR/"
    keep_newest_dumps "$VERIFIED_DUMPS_DIR" "$PREDEPLOY_DUMP_RETENTION"
  fi
  rm -f -- "$DEPLOYING_FILE"
}

docker_config="$(mktemp -d "$STATE_DIR/docker-config.XXXXXX")"

deployed_revision=""
if [[ -f "$DEPLOYED_REVISION_FILE" ]]; then
  deployed_revision="$(<"$DEPLOYED_REVISION_FILE")"
fi

target_revision=""
image_ref=""
predeploy_dump=""

if [[ -f "$DEPLOYING_FILE" ]]; then
  mapfile -t interrupted <"$DEPLOYING_FILE"
  target_revision="${interrupted[0]:-unknown}"
  image_ref="${interrupted[1]:-}"
  predeploy_dump="${interrupted[2]:-}"
  if [[ "${interrupted[3]:-}" == verified ]]; then
    echo "A previous run verified $target_revision but did not finish recording it; recording it now."
    record_verified_release
    deployed_revision="$target_revision"
  elif [[ "$target_revision" == "$deployed_revision" ]]; then
    rm -f -- "$DEPLOYING_FILE"
  else
    deployment_failed "A previous run stopped while deploying $target_revision, before the release was verified; rolling it back."
  fi
  target_revision=""
  image_ref=""
  predeploy_dump=""
fi

export GIT_SSH_COMMAND="ssh -i $GIT_DEPLOY_KEY_FILE -o IdentitiesOnly=yes -o StrictHostKeyChecking=yes -o UserKnownHostsFile=$KNOWN_HOSTS_FILE"

target_revision="$({
  git ls-remote --exit-code "$REPOSITORY" "refs/heads/$BRANCH"
} | awk 'NR == 1 { print $1 }')"

[[ "$target_revision" =~ ^[0-9a-f]{40}$ ]] || fail "Origin returned an invalid production revision."

if [[ "$deployed_revision" == "$target_revision" ]]; then
  echo "CER production is already deployed at $target_revision."
  exit 0
fi

if [[ -f "$FAILED_REVISION_FILE" && "$(<"$FAILED_REVISION_FILE")" == "$target_revision" ]]; then
  fail "Revision $target_revision already failed to deploy and was rolled back." \
    "Remove $FAILED_REVISION_FILE to retry it."
fi

readonly image_tag="$IMAGE_REPOSITORY:$target_revision"

echo "Authenticating to GitHub Container Registry..."
docker --config "$docker_config" login ghcr.io \
  --username "$GHCR_USERNAME" \
  --password-stdin <"$GHCR_TOKEN_FILE" >/dev/null

echo "Pulling production image for origin/$BRANCH at $target_revision..."
docker --config "$docker_config" pull "$image_tag"

image_ref="$(resolve_image_digest "$image_tag")"
[[ "$image_ref" == "$IMAGE_REPOSITORY@sha256:"* ]] || fail "Could not resolve the production image digest."

[[ "$(image_revision "$image_ref")" == "$target_revision" ]] \
  || fail "Image revision label does not match origin/$BRANCH."

release_dir="$RELEASES_DIR/$target_revision"
if [[ ! -d "$release_dir" ]]; then
  candidate_dir="$(mktemp -d "$STATE_DIR/candidate.XXXXXX")"
  extract_container="$(docker create "$image_ref")"
  docker cp "$extract_container:/app/docker/." "$candidate_dir/"
  docker rm "$extract_container" >/dev/null
  extract_container=""
  mv "$candidate_dir" "$release_dir"
  candidate_dir=""
fi

[[ -f "$release_dir/compose.yaml" ]] || fail "Production image does not contain docker/compose.yaml."
[[ -f "$release_dir/envs/base.env" ]] || fail "Production image does not contain docker/envs/base.env."
[[ -f "$release_dir/envs/prod.env" ]] || fail "Production image does not contain docker/envs/prod.env."

echo "Deploying CER production revision $target_revision..."
release_compose "$release_dir" "$image_ref" config --quiet
release_compose "$release_dir" "$image_ref" pull db
release_compose "$release_dir" "$image_ref" up -d db

new_dump="$PENDING_DUMPS_DIR/$(date -u +%Y%m%dT%H%M%SZ)-$$-$target_revision.dump"
echo "Dumping the production database before migrate..."
if ! "$SCRIPT_DIR/dump-database.sh" cer-prod-db "$new_dump"; then
  fail "Pre-migrate database dump failed; migrate was not run."
fi
predeploy_dump="$new_dump"
keep_newest_dumps "$PENDING_DUMPS_DIR" "$PENDING_DUMP_RETENTION"

write_deploying started

if ! release_compose "$release_dir" "$image_ref" run --rm migrate; then
  deployment_failed "Migration failed."
fi
if ! release_compose "$release_dir" "$image_ref" up -d --no-build backend worker; then
  deployment_failed "Could not start the new backend and worker."
fi
if ! http_is_healthy; then
  deployment_failed "Deployment did not pass the local HTTP health check."
fi
if [[ "$(docker inspect --format '{{.State.Running}}' cer-prod-worker)" != true ]]; then
  deployment_failed "Deployment failed: cer-prod-worker is not running."
fi

write_deploying verified
record_verified_release

echo "CER production deployed successfully at $target_revision."
