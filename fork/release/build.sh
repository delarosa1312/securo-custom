#!/usr/bin/env bash
# Build (and with --push publish) the custom backend and frontend images for one release.
# The images are built from `git archive` of the commit, never from the working tree, so nothing untracked
# (configuration, caches, node_modules) can reach an image.
#
# Usage: fork/release/build.sh <version> [--commit <rev>] [--push | --load | --check] [--platforms <list>]
#                              [--by-digest | --merge <dir>]
#   <version>    v<upstream X.Y.Z>-custom.<n>, for example v0.22.0-custom.1 (also the image tag, verbatim)
#   --commit     what to build; default the commit the tag <version> points to. With --push the tag must
#                exist and point to it.
#   --push       build every platform and push to the registry (CI, on a release tag)
#   --load       build one platform and load it into the local Docker (default; local proof and rehearsal),
#                tagged <version>-local so it never stands in for the published image
#   --check      build every platform, keep nothing (CI dry run)
#   --platforms  default linux/amd64,linux/arm64 for --push and --check, the host platform for --load
#   --by-digest  with --push and one platform: push that platform's images untagged, by digest only (CI runs one
#                native runner per platform)
#   --merge      with --push or --check: build nothing; combine the images.env of every per-platform run found
#                under <dir> (one per platform of --platforms, same version and commit). With --push, tag the
#                multi-platform image <version> from the pushed digests.
# Environment: FORK_IMAGE_PREFIX (default ghcr.io/delarosa1312), FORK_IMAGE_SUFFIX (appended to the local tag
# with --load, default -local), FORK_RELEASE_OUT (where images.env is written, default the current folder),
# FORK_RELEASE_BASE_REF (the branch releases come from, default origin/main).
# A published version is immutable: --push refuses a version whose image already exists in the registry.
# Takes the heavy lock of fork/tools/test.sh and stack.sh, so it never builds alongside another heavy run.
set -euo pipefail
root="$(git -C "$(dirname "$0")" rev-parse --show-toplevel)"
repo_url="https://github.com/delarosa1312/securo-custom"
prefix="${FORK_IMAGE_PREFIX:-ghcr.io/delarosa1312}"
base_ref="${FORK_RELEASE_BASE_REF:-origin/main}"
out_dir="${FORK_RELEASE_OUT:-$PWD}"

die() { echo "build.sh: $*" >&2; exit 1; }

version="${1:-}"
[[ -n $version ]] || { sed -n '2,25p' "$0" >&2; exit 2; }
shift
commit_arg="" mode="load" platforms="" by_digest="" merge_dir=""
while (($#)); do
  case "$1" in
    --commit) commit_arg="${2:?--commit needs a revision}"; shift 2 ;;
    --push) mode="push"; shift ;;
    --load) mode="load"; shift ;;
    --check) mode="check"; shift ;;
    --platforms) platforms="${2:?--platforms needs a list}"; shift 2 ;;
    --by-digest) by_digest=1; shift ;;
    --merge) merge_dir="${2:?--merge needs a folder}"; shift 2 ;;
    *) die "unknown argument $1" ;;
  esac
done

if [[ -n $by_digest ]]; then
  [[ $mode == push && -z $merge_dir ]] || die "--by-digest goes with --push, not --merge"
  [[ -n $platforms && $platforms != *,* ]] || die "--by-digest takes one platform"
fi
if [[ -n $merge_dir ]]; then
  [[ $mode == push || $mode == check ]] || die "--merge goes with --push or --check"
  [[ -d $merge_dir ]] || die "no folder $merge_dir"
fi

source "$root/fork/release/version.sh"
upstream_base="$(release_upstream_base "$version")" || die "version must look like v0.22.0-custom.1, got '$version'"

if [[ -n $commit_arg ]]; then
  commit="$(git -C "$root" rev-parse --verify "$commit_arg^{commit}")" || die "no commit $commit_arg"
else
  commit="$(git -C "$root" rev-parse --verify -q "refs/tags/$version^{commit}")" ||
    die "tag $version does not exist; pass --commit to build another revision"
fi
if [[ $mode == push ]]; then
  tagged="$(git -C "$root" rev-parse --verify -q "refs/tags/$version^{commit}")" || die "--push needs the tag $version"
  [[ $tagged == "$commit" ]] || die "tag $version points to $tagged, not $commit"
fi
git -C "$root" merge-base --is-ancestor "$commit" "$base_ref" || die "$commit is not on $base_ref"
git -C "$root" rev-parse --verify -q "refs/tags/$upstream_base^{commit}" >/dev/null ||
  die "upstream tag $upstream_base is missing (git fetch upstream --tags)"
git -C "$root" merge-base --is-ancestor "$upstream_base" "$commit" ||
  die "$commit does not contain upstream $upstream_base: the version names the wrong base"

case "$mode" in
  load)
    platforms="${platforms:-linux/$(docker version --format '{{.Server.Arch}}')}"
    [[ $platforms != *,* ]] || die "--load takes one platform"
    output=(--load)
    tag_suffix="${FORK_IMAGE_SUFFIX--local}"
    ;;
  push)
    platforms="${platforms:-linux/amd64,linux/arm64}" tag_suffix=""
    output=(--push)
    [[ -z $by_digest ]] || output=()
    ;;
  check) platforms="${platforms:-linux/amd64,linux/arm64}"; output=(--output type=cacheonly); tag_suffix="" ;;
esac

if [[ $mode == push ]]; then
  # Checked again by --merge: the per-platform runs push no tag, so only the merge could replace one.
  for name in backend frontend; do
    ! docker buildx imagetools inspect "$prefix/securo-$name:$version" >/dev/null 2>&1 ||
      die "$prefix/securo-$name:$version is already published; a version is never rebuilt, cut the next one"
  done
fi

# One KEY's value from an images.env (read as data, never sourced).
env_get() { sed -n "s/^$2=//p" "$1" | tail -n 1; }

if [[ -n $merge_dir ]]; then
  want_mode="$mode"
  [[ $mode == push ]] && want_mode="push-by-digest"
  declare -A seen=() digests=()
  mapfile -t envs < <(find "$merge_dir" -name images.env | sort)
  ((${#envs[@]})) || die "no images.env under $merge_dir"
  for env in "${envs[@]}"; do
    [[ $(env_get "$env" VERSION) == "$version" ]] || die "$env is not version $version"
    [[ $(env_get "$env" COMMIT) == "$commit" ]] || die "$env is not commit $commit"
    [[ $(env_get "$env" MODE) == "$want_mode" ]] || die "$env is mode $(env_get "$env" MODE), not $want_mode"
    platform="$(env_get "$env" PLATFORMS)"
    [[ ,$platforms, == *,"$platform",* && $platform != *,* ]] || die "$env has platform '$platform', not one of $platforms"
    [[ -z ${seen[$platform]:-} ]] || die "platform $platform appears twice under $merge_dir"
    seen[$platform]=1
    for key in BACKEND FRONTEND; do
      digest="$(env_get "$env" "${key}_DIGEST")"
      [[ $mode != push || $digest =~ ^sha256:[0-9a-f]{64}$ ]] || die "$env has no ${key}_DIGEST"
      digests[$key]+=" $digest"
    done
  done
  IFS=, read -ra want <<<"$platforms"
  for platform in "${want[@]}"; do [[ -n ${seen[$platform]:-} ]] || die "no build of $platform under $merge_dir"; done

  mkdir -p "$out_dir"
  : >"$out_dir/images.env"
  for name in backend frontend; do
    key="${name^^}" repo="$prefix/securo-$name" index=""
    if [[ $mode == push ]]; then
      refs=()
      for digest in ${digests[$key]}; do refs+=("$repo@$digest"); done
      echo "tagging $repo:$version from ${refs[*]}" >&2
      docker buildx imagetools create -t "$repo:$version" "${refs[@]}"
      index="$(docker buildx imagetools inspect "$repo:$version" --format '{{json .Manifest}}' |
        python3 -c 'import json,sys; print(json.load(sys.stdin).get("digest",""))')"
      [[ -n $index ]] || die "could not read the digest of $repo:$version"
    fi
    printf '%s_IMAGE=%s\n%s_DIGEST=%s\n' "$key" "$repo:$version" "$key" "$index" >>"$out_dir/images.env"
  done
  printf 'VERSION=%s\nCOMMIT=%s\nUPSTREAM_BASE=%s\nMODE=%s\nPLATFORMS=%s\n' \
    "$version" "$commit" "$upstream_base" "$mode" "$platforms" >>"$out_dir/images.env"
  cat "$out_dir/images.env"
  exit 0
fi

state_dir="${XDG_CACHE_HOME:-$HOME/.cache}/securo-custom"
tmp_root="${FORK_RELEASE_TMP:-${RUNNER_TEMP:-$state_dir}}"
mkdir -p "$out_dir" "$state_dir" "$tmp_root"
ctx="$(mktemp -d "$tmp_root/release-ctx.XXXXXX")"
trap 'rm -rf "$ctx"' EXIT
git -C "$root" archive "$commit" backend frontend | tar -x -C "$ctx"

exec 9>"$state_dir/heavy.lock"
if ! flock -n 9; then echo "another heavy run holds the lock; waiting..." >&2; flock 9; fi

created="$(git -C "$root" show -s --format=%cI "$commit")"
: >"$out_dir/images.env"
build() {
  local name="$1" image="$prefix/securo-$1:$version$tag_suffix" meta="$ctx/$1.metadata.json"
  local target=(-t "$image")
  shift
  if [[ -n $by_digest ]]; then
    image="$prefix/securo-$name"
    target=(--output "type=image,name=$image,push-by-digest=true,name-canonical=true,push=true")
  fi
  echo "building $image ($platforms) from $commit" >&2
  docker buildx build "$ctx/$name" -f "$ctx/$name/Dockerfile" \
    --platform "$platforms" "${output[@]}" --metadata-file "$meta" --provenance=false \
    "${target[@]}" \
    --label "org.opencontainers.image.source=$repo_url" \
    --label "org.opencontainers.image.revision=$commit" \
    --label "org.opencontainers.image.version=$version" \
    --label "org.opencontainers.image.created=$created" \
    --label "org.opencontainers.image.licenses=AGPL-3.0" \
    --label "org.opencontainers.image.title=securo-$name" \
    --label "org.opencontainers.image.description=Securo Custom $name ($version, upstream $upstream_base)" \
    --label "io.github.delarosa1312.securo-custom.upstream-base=$upstream_base" \
    "$@"
  # With --push the registry digest of the image index (of the one platform's manifest with --by-digest); with
  # --load the local image id.
  local digest
  digest="$(python3 -c 'import json,sys; m=json.load(open(sys.argv[1])); print(m.get("containerimage.digest",""))' "$meta")"
  local key="${name^^}"
  printf '%s_IMAGE=%s\n%s_DIGEST=%s\n' "$key" "$image" "$key" "$digest" >>"$out_dir/images.env"
}
[[ -z $by_digest ]] || mode="push-by-digest"
build backend
build frontend --build-arg "VITE_APP_VERSION=$version"
printf 'VERSION=%s\nCOMMIT=%s\nUPSTREAM_BASE=%s\nMODE=%s\nPLATFORMS=%s\n' \
  "$version" "$commit" "$upstream_base" "$mode" "$platforms" >>"$out_dir/images.env"
cat "$out_dir/images.env"
