#!/usr/bin/env bash
set -euo pipefail

# The build job never sees a package-write token. Only publish the checked
# archive from this workflow, and never let a rerun roll back latest.
[[ "$GITHUB_REF" == refs/heads/main ]]
[[ "$VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]
[[ "$TAG" == "$VERSION-${GITHUB_SHA:0:12}" ]]
image="ghcr.io/${GITHUB_REPOSITORY_OWNER,,}/cliplab-web"
source_image="cliplab-web:$TAG"
export DOCKER_CONFIG
DOCKER_CONFIG=$(mktemp -d "$RUNNER_TEMP/ghcr.XXXXXXXX")
printf '%s' "$GH_TOKEN" | docker login ghcr.io -u "$GITHUB_ACTOR" --password-stdin
trap 'docker logout ghcr.io >/dev/null' EXIT

publish_tag() {
  local target="$image:$1"
  docker tag "$source_image" "$target"
  docker push "$target"
  printf -- '- `%s`\n' "$target" >> "$GITHUB_STEP_SUMMARY"
}

printf '### ClipLab Web · linux/amd64\n\n' >> "$GITHUB_STEP_SUMMARY"
publish_tag "sha-$GITHUB_SHA"

main_sha=$(gh api "repos/$GITHUB_REPOSITORY/commits/main" --jq .sha)
if [[ "$main_sha" != "$GITHUB_SHA" ]]; then
  echo "A newer commit is on main. Keeping the current version and latest tags." >> "$GITHUB_STEP_SUMMARY"
  exit 0
fi

# Reserve the version on its first successful build. A registry or permission
# error is not evidence of a missing tag.
if result=$(docker manifest inspect "$image:$VERSION" 2>&1); then
  printf -- '- Existing version `%s:%s` kept.\n' "$image" "$VERSION" >> "$GITHUB_STEP_SUMMARY"
elif grep -Eiq 'no such manifest|manifest unknown|manifest_unknown' <<< "$result"; then
  publish_tag "$VERSION"
else
  printf '::error::Cannot check version tag: %s\n' "$result" >&2
  exit 1
fi

publish_tag latest
