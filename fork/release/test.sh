#!/usr/bin/env bash
# Tests for fork/release: version parsing, build.sh refusals (all before any Docker build) and the rollback
# section of record.py, in a throwaway clone so no test tag ever lands in the shared repository.
# Usage: fork/release/test.sh
set -uo pipefail
src="$(git -C "$(dirname "$0")" rev-parse --show-toplevel)"
tmp="$(mktemp -d "${XDG_CACHE_HOME:-$HOME/.cache}/securo-custom-release-test.XXXXXX")"
trap 'rm -rf "$tmp"' EXIT
fail=0
ok() { echo "ok    $1"; }
bad() { echo "FAIL  $1"; fail=1; }
expect() { # expect <name> <expected exit: 0|nonzero> <grep pattern or -> -- command...
  local name="$1" want="$2" pattern="$3" out code
  shift 4
  out="$("$@" 2>&1)"
  code=$?
  if [[ $want == 0 && $code != 0 ]] || [[ $want != 0 && $code == 0 ]]; then
    bad "$name (exit $code): $out"
  elif [[ $pattern != - ]] && ! grep -qE -- "$pattern" <<<"$out"; then
    bad "$name: no /$pattern/ in: $out"
  else
    ok "$name"
  fi
}

source "$src/fork/release/version.sh"
for v in v0.22.0-custom.1 v1.0.10-custom.12; do expect "version $v accepted" 0 - -- release_upstream_base "$v"; done
for v in 0.22.0-custom.1 v0.22.0-custom.0 v0.22.0-custom.01 v0.22-custom.1 v0.22.0-custom.1-rc v0.22.0 latest; do
  expect "version $v refused" 1 - -- release_upstream_base "$v"
done
expect "base of v0.22.0-custom.3" 0 '^v0\.22\.0$' -- release_upstream_base v0.22.0-custom.3

# A clone that shares objects with the real repository; its tags and branches are its own.
git clone -q --shared --no-checkout "$src" "$tmp/repo"
cd "$tmp/repo"
git checkout -q --detach "$(git -C "$src" rev-parse HEAD)"
git update-ref refs/remotes/origin/main HEAD
git tag -l 'v*-custom.*' | xargs -r git tag -d >/dev/null  # real releases would change the "previous release"
head="$(git rev-parse HEAD)"
build="$tmp/repo/fork/release/build.sh"
record="$tmp/repo/fork/release/record.py"
# The scripts under test come from the working tree, which may be ahead of HEAD.
mkdir -p fork/release && cp "$src"/fork/release/{build.sh,record.py,version.sh} fork/release/

expect "build refuses a bad version" 1 "version must look like" -- "$build" v0.22.0
expect "build refuses a missing tag" 1 "tag v0.22.0-custom.7 does not exist" -- "$build" v0.22.0-custom.7
off_main="$(git commit-tree -p HEAD -m "synthetic: not on main" "HEAD^{tree}")"
expect "build refuses a commit off main" 1 "is not on origin/main" -- "$build" v0.22.0-custom.7 --commit "$off_main"
# A synthetic upstream tag HEAD does not contain, so the check holds whatever base main is on.
git tag v99.0.0 "$off_main"
expect "build refuses the wrong base" 1 "does not contain upstream v99.0.0" -- "$build" v99.0.0-custom.1 --commit HEAD
git tag -d v99.0.0 >/dev/null
expect "build refuses a missing base tag" 1 "upstream tag v98.0.0 is missing" -- "$build" v98.0.0-custom.1 --commit HEAD
expect "build --push needs the tag" 1 "--push needs the tag" -- "$build" v0.22.0-custom.7 --commit HEAD --push
git tag v0.22.0-custom.7 "$head~1" 2>/dev/null
expect "build --push refuses a tag on another commit" 1 "points to" -- "$build" v0.22.0-custom.7 --commit HEAD --push
git tag -d v0.22.0-custom.7 >/dev/null
expect "build --by-digest needs --push" 1 "--by-digest goes with --push" -- \
  "$build" v0.22.0-custom.7 --commit HEAD --check --by-digest --platforms linux/arm64
expect "build --by-digest takes one platform" 1 "--by-digest takes one platform" -- \
  "$build" v0.22.0-custom.7 --commit HEAD --push --by-digest --platforms linux/amd64,linux/arm64
expect "build --merge refuses --load" 1 "--merge goes with --push or --check" -- \
  "$build" v0.22.0-custom.7 --commit HEAD --load --merge "$tmp"

# Merging per-platform runs (the CI matrix). Check mode needs no registry; the base is whatever main is on.
base="$(git describe --tags --abbrev=0 --match 'v[0-9]*.[0-9]*.[0-9]*' --exclude '*-*' HEAD)"
v="$base-custom.7"
platform_env() { # platform_env <folder> <platform> <mode> [commit] [digest]
  mkdir -p "$tmp/$1/${2#linux/}"
  printf 'BACKEND_IMAGE=x\nBACKEND_DIGEST=%s\nFRONTEND_IMAGE=x\nFRONTEND_DIGEST=%s\nVERSION=%s\nCOMMIT=%s\nMODE=%s\nPLATFORMS=%s\n' \
    "${5:-}" "${5:-}" "$v" "${4:-$head}" "$3" "$2" >"$tmp/$1/${2#linux/}/images.env"
}
platform_env m-ok linux/amd64 check && platform_env m-ok linux/arm64 check
expect "build --check --merge combines the platforms" 0 '^PLATFORMS=linux/amd64,linux/arm64$' -- \
  env FORK_RELEASE_OUT="$tmp/m-ok" "$build" "$v" --commit HEAD --check --merge "$tmp/m-ok"
platform_env m-missing linux/amd64 check
expect "build --merge refuses a missing platform" 1 "no build of linux/arm64" -- \
  env FORK_RELEASE_OUT="$tmp/out" "$build" "$v" --commit HEAD --check --merge "$tmp/m-missing"
platform_env m-commit linux/amd64 check && platform_env m-commit linux/arm64 check "$head~1"
expect "build --merge refuses another commit" 1 "is not commit $head" -- \
  env FORK_RELEASE_OUT="$tmp/out" "$build" "$v" --commit HEAD --check --merge "$tmp/m-commit"
platform_env m-mode linux/amd64 check && platform_env m-mode linux/arm64 push-by-digest
expect "build --merge refuses a mixed mode" 1 "not check" -- \
  env FORK_RELEASE_OUT="$tmp/out" "$build" "$v" --commit HEAD --check --merge "$tmp/m-mode"
platform_env m-twice/a linux/amd64 check && platform_env m-twice/b linux/amd64 check
expect "build --merge refuses a platform twice" 1 "appears twice" -- \
  env FORK_RELEASE_OUT="$tmp/out" "$build" "$v" --commit HEAD --check --merge "$tmp/m-twice"
# --push --merge: the registry lookups go to an unresolvable prefix, so nothing leaves the machine.
git tag "$v" HEAD
platform_env m-digest linux/amd64 push-by-digest "$head" "sha256:$(printf '0%.0s' {1..64})"
platform_env m-digest linux/arm64 push-by-digest
expect "build --push --merge refuses a missing digest" 1 "no BACKEND_DIGEST" -- \
  env FORK_IMAGE_PREFIX=registry.invalid/none FORK_RELEASE_OUT="$tmp/out" "$build" "$v" --push --merge "$tmp/m-digest"
git tag -d "$v" >/dev/null

# Rollback section. Upstream's head and the fork root's parent are read, not assumed: a sync moves the head.
py_record() { python3 -c "import sys; sys.path.insert(0, 'fork/release'); import record; $1"; }
up_head="$(py_record 'print(*record.heads("HEAD", "backend/alembic/versions"))')"
root_parent="$(py_record 'print(*record.fork_root_parent("HEAD"))')"
# First release: back to stock removes the whole fork line, then its root. Synthetic: the root sits on
# upstream's head, as it does until the first sync that brings an upstream migration.
sed -i "s/^down_revision = \"$root_parent\"/down_revision = \"$up_head\"/" backend/alembic/fork_versions/f000_fork_root.py
git commit -q -am "synthetic: the fork root on upstream's head"
expect "record: first release rolls back to stock" 0 'downgrade fork@f000`; `alembic downgrade fork@f000-1`' -- \
  "$record" v0.22.0-custom.1 --commit HEAD
# A first release cut after a sync moved upstream past the fork root's parent: only the restore applies.
printf 'revision = "998"\ndown_revision = "%s"\n' "$up_head" >backend/alembic/versions/998_synthetic.py
git add -f backend/alembic/versions/998_synthetic.py && git commit -q -m "synthetic: a sync before the first release"
expect "record: first release after a sync is restore only" 0 "a downgrade cannot take it back" -- \
  "$record" v0.22.0-custom.1 --commit HEAD
git checkout -q --detach "$head"
# A previous release at the same fork head: no migration, switch the tag.
git tag v0.22.0-custom.1 HEAD
git tag v0.23.0-custom.1 HEAD
expect "record: an older base is not the newest" 0 '^false$' -- "$record" v0.22.0-custom.5 --is-newest
expect "record: a newer base is the newest" 0 '^true$' -- "$record" v0.23.0-custom.2 --is-newest
git tag -d v0.23.0-custom.1 >/dev/null
git commit -q --allow-empty -m "synthetic: a release without a migration"
git update-ref refs/remotes/origin/main HEAD
expect "record: no migration since the previous release" 0 'No migration since the previous release' -- \
  "$record" v0.22.0-custom.2 --commit HEAD
# A release that adds a fork migration: downgrade to the previous release's fork head.
prev_head="$(python3 -c 'import sys; sys.path.insert(0, "fork/release"); import record; print(record.fork_head("HEAD"))')"
cat >"backend/alembic/fork_versions/f999_synthetic.py" <<EOF
revision = "f999"
down_revision = "$prev_head"
branch_labels = None
depends_on = None
EOF
git add -f backend/alembic/fork_versions/f999_synthetic.py && git commit -q -m "synthetic: a fork migration"
expect "record: downgrade to the previous fork head" 0 "downgrade fork@$prev_head\`" -- "$record" v0.22.0-custom.3 --commit HEAD
expect "record: previous release is the newest older tag" 0 'Previous release: `v0.22.0-custom.1`' -- \
  "$record" v0.22.0-custom.3 --commit HEAD
expect "record: annotated and multi-line ids parse" 0 "^f999 \\['a', 'b'\\]$" -- python3 -c '
import sys; sys.path.insert(0, "fork/release"); import record
print(*record.migration_ids("revision: str = \"f999\"\ndown_revision: tuple = (\n    \"a\",  # \"x\"\n    \"b\",\n)\n"))'
# A release that moves upstream's line (a sync): only the restore applies.
cat >"backend/alembic/versions/999_synthetic.py" <<EOF
revision = "999"
down_revision = "$up_head"
branch_labels = None
depends_on = None
EOF
git add -f backend/alembic/versions/999_synthetic.py && git commit -q -m "synthetic: an upstream migration"
expect "record: upstream migration means restore only" 0 "a downgrade cannot take it back" -- \
  "$record" v0.22.0-custom.4 --commit HEAD
expect "record: patch list read from UPSTREAM.md" 0 '\| Fork migration line \(D-003\) \| #1 \|' -- \
  "$record" v0.22.0-custom.4 --commit HEAD

exit $fail
