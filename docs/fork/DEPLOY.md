# Build, deploy, back up, recover

Matheus operates Coolify; nothing here assumes access to it from a session. Facts were read from upstream
`v0.22.0` and rehearsed locally on synthetic data (#2). Coolify labels below follow its documentation and may
differ slightly between Coolify versions. Approvals: staging first; production only with Matheus's explicit yes
after staging verification and a fresh backup, deployed by him.

## What runs in production

One backend image serves every service that runs backend code, so a custom release replaces all of them at once
with the same tag.

| Service | Image | Command | Notes |
| --- | --- | --- | --- |
| `db` | `pgvector/pgvector:pg16` | | volume `pgdata` |
| `redis` | `redis:8-alpine` | | no volume |
| `migrate` | backend | `alembic upgrade heads` (stock `v0.22.0`: `upgrade head`) | one-shot, runs before the rest |
| `backend` | backend | `uvicorn app.main:app` on 8000 | health: `GET /api/health` |
| `celery-worker` | backend | `celery -A app.worker worker --concurrency=2` | |
| `celery-beat` | backend | `celery -A app.worker beat` | exactly one instance |
| `mcp-server` | backend | `uvicorn mcp_server.main:app` on 8765 | Compose profile `agents` upstream |
| `plugins-runner`, `plugins-egress` | backend | plugin sandbox and proxy | Compose profile `plugins`, only if used |
| `frontend` | frontend | nginx on 8080 | needs `BACKEND_URL` |

Every backend-image service except `migrate` refuses to start unless the database is at the migration heads
(`alembic current --check-heads`), and `migrate` refuses a database that carries a revision its image does not
know. An image and a database that disagree fail closed (rehearsed, step 4 below).

## Images and versions

- Registry: `ghcr.io/delarosa1312/securo-backend` and `ghcr.io/delarosa1312/securo-frontend`, public: no pull
  credentials anywhere. The repository is public too, which serves the AGPL source offer: each image carries
  `org.opencontainers.image.source` and `.revision` labels, the app's sidebar shows the version, and the release
  page links the exact source.
- Version and image tag: `v<upstream>-custom.<n>`, verbatim with the `v`, for example `v0.22.0-custom.1`. `n`
  starts at 1 for each upstream base. Never `latest`: no `latest` tag is ever pushed.
- The frontend is built with `VITE_APP_VERSION=<version>`, so the sidebar shows `v0.22.0-custom.1`.
- Architectures: `linux/amd64` and `linux/arm64`, as upstream.

### Releasing (coordinator)

1. `main` holds what ships; checks, tests and E2E are green on it.
2. Tag the merge commit on `main` and push the tag: `git tag -a v0.22.0-custom.1 -m v0.22.0-custom.1 <commit>`,
   `git push origin v0.22.0-custom.1`.
3. `.github/workflows/fork-release.yml` builds each platform on its own native runner in parallel (`linux/amd64`
   on `ubuntu-24.04`, `linux/arm64` on `ubuntu-24.04-arm`, no emulation): `fork/release/build.sh <version> --push
   --by-digest --platforms <platform>` pushes that platform's images untagged (refuses a version that is not
   `v<X.Y.Z>-custom.<n>`, a commit not on `main`, or a commit that does not contain upstream tag `v<X.Y.Z>`;
   builds from `git archive` of the commit, so nothing untracked reaches an image). Once both succeed,
   `build.sh <version> --push --merge <folder>` tags `<version>` as the multi-platform image from their digests,
   then `fork/release/record.py` writes the record and the GitHub release (not a prerelease) is published with it
   as notes.
4. First release only: GHCR may create the two packages as private. In github.com > Your profile > Packages >
   `securo-backend` > Package settings > Danger Zone > Change visibility > Public; the same for
   `securo-frontend`. Check from any machine with no login: `docker buildx imagetools inspect
   ghcr.io/delarosa1312/securo-backend:<version>` prints the digests.
5. Commit the record: `fork/release/record.py <version> --registry > docs/fork/releases/<version>.md` (digests
   read anonymously from GHCR), in a small pull request.
   The same pull request folds the CI durations of the release's last merged PR into `backend/.test_durations`
   (`gh run download <run-id> --pattern 'test-durations-*'`, then `.github/ci/merge_test_durations.py` with the eight
   copies), so the eight shards stay balanced as tests are added (D-052).

A version is immutable: the workflow refuses a version that already has a release, and `build.sh --push` one
whose images are already in GHCR; a failed or wrong release is followed by the next number. The GitHub release
is marked latest only when no tagged custom version sorts above it.

Dry run: Actions > Fork release > Run workflow (any branch, a version label) builds both images for both
architectures the same way, with `--check` instead of `--push`, read-only permissions, and publishes nothing. Locally: `fork/release/build.sh <version> --commit
HEAD` builds and loads the host's architecture as `...:<version>-local`, a tag that never stands in for the
published one.

### Release record

`docs/fork/releases/<version>.md`, also the GitHub release notes: upstream base and its commit, source commit,
migration heads (upstream's and ours), the image digests, the previous release and the exact rollback commands
(or that only the restore applies), and the patches carried (from the inventory in `UPSTREAM.md`). Example of
the rollback section for the first release:

```text
Previous release: stock upstream images (what production ran before its first custom release).
Rollback A (keeps data entered since the deploy), with this release's image, then the previous images:
  alembic downgrade fork@f000; alembic downgrade fork@f000-1
Rollback B: restore the pre-deploy dump and volumes, then deploy the previous images.
```

## Deploy files (`fork/deploy/`)

| File | What |
| --- | --- |
| `production.override.yml` | on top of `docker-compose.prod.yml`: the image of every backend service and the frontend, tag `${SECURO_CUSTOM_TAG:?}` (required: an empty tag stops the deploy instead of pulling something else). Nothing else. |
| `staging.override.yml` | on top of the production override: health checks for `frontend`, `celery-worker`, `mcp-server`; memory and CPU limits; no host ports |
| `coolify/production.yml`, `coolify/staging.yml` | the single files Coolify takes, rendered by `render.py`: anchors expanded, `x-` fields dropped, `mcp-server` without its profile (so it starts whatever Coolify does with profiles), plugin services left out. Never edit them; `check.sh` fails when they are stale |
| `rehearsal.override.yml`, `rehearse.sh`, `rehearsal_probe.py` | the local rehearsal below |

Compose CLI equivalent: `docker compose -f docker-compose.prod.yml -f fork/deploy/production.override.yml up -d`.
With plugins with code: add `--profile plugins`; the override already gives both plugin services our image.
Production does not use them; to add them in Coolify later, paste the two services from
`docker-compose.prod.yml` with our image line.

### Health checks and limits (staging)

Measured on the local rehearsal (synthetic data, idle, then three 24-month Cash Flow requests): backend 182 MiB,
celery-worker 243 MiB, celery-beat 137 MiB, mcp-server 116 MiB, db 21 to 44 MiB, redis 7 to 26 MiB, frontend
15 MiB. Limits assume one user, a few years of transactions and the built-in `native` embeddings (a model of about
0.5 GB loaded on demand by the backend and the worker):

| Service | Memory | CPUs | Health check |
| --- | --- | --- | --- |
| db | 1 GiB | 1.0 | upstream's `pg_isready` |
| redis | 128 MiB | 0.25 | upstream's `redis-cli ping` |
| migrate | 512 MiB | 1.0 | one-shot |
| backend | 1.5 GiB | 1.0 | upstream's `GET /api/health` |
| celery-worker | 1.5 GiB | 1.0 | `celery inspect ping` of itself, every 2 minutes |
| celery-beat | 384 MiB | 0.25 | none (no cheap probe; `restart: unless-stopped`) |
| mcp-server | 512 MiB | 0.5 | `GET /health` on 8765 |
| frontend | 128 MiB | 0.5 | `wget --spider` on 8080 |

A service over its memory limit is killed and restarted by Docker. Production keeps upstream's settings (no
limits) until staging has run on these numbers; adopting them later is a separate change to the production
override.

### Refund rule review (once, for the upgrade to `v0.28.0`)

The upgrade marks categories as income from their names and history, and refunds in every other category stop
counting as income (D-053). Before the deploy, with the old release still running, print what it will mark and which
past months change (read-only; `c` as in the production check, the file is `fork/deploy/refund_rule_review.sql`):

```bash
docker exec -i "$(c db)" psql -U postgres -d securo < refund_rule_review.sql
```

Look for "only credits" and "credits outweigh debits" on a category that is really spending: one large refund is
enough. After the upgrade open it in Categories and turn its income mark off, before relying on a past month; turn it
on for an income category the list misses. Balances and net worth never depend on the mark.

Then open Recurring with the detected filter: every detected schedule is paused. Resume the ones you want; delete the
others, which dismisses them for good.

Rollback for this release: B, or `alembic downgrade 135` (not `fork@`: the fork line does not move) and the
`v0.23.0-custom.10` images, which keeps later entries but drops what only `v0.28.0` stores (income marks, refund links,
detected-schedule dismissals, assistant memory and routines).

### Trial on a copy (before the deploy, on the server)

`fork/deploy/trial_upgrade.sh` restores a dump into a throwaway database on a network with no way out, runs the
release's migrations there, and removes everything it started. It touches no live container, volume or database: it
reads the dump file and downloads the release's image. It prints the free disk, the revisions before and after, how many
detected patterns were stopped, the refund rule review (from the copy, not production), and every column whose
values changed. The output names categories and holds amounts: keep it private.

```bash
cd ~/securo-backups && bash trial_upgrade.sh "$F.dump" v0.28.0-custom.1 refund_rule_review.sql
```

The last line must be `TRIAL OK`. For this release expect only `categories.source_key` and
`category_groups.source_key` (labels upstream fills in) among the changed columns. `accounts` and `transactions`
appear too if one bank connection held the same account twice (upstream v0.26.0 sets one aside), and `assets` ones
if a holding is priced in agorot (now shekels). Anything else in the list: stop and ask.

## Rehearsal (local, synthetic, before every release that changes migrations)

`fork/deploy/rehearse.sh` runs one Compose project, `securo-custom-rehearsal`, whose volumes survive every switch of
images, like a Coolify resource's volumes survive a redeploy (loopback ports 23000, 28000, 28765; never production
data). The #2 rehearsal (main `e4d38e4b`, local images of `v0.22.0-custom.1`), transcript in the pull request:

```bash
fork/deploy/rehearse.sh stock 0.22.0                     # 1. upstream's own v0.22.0 compose and images
fork/deploy/rehearse.sh seed && fork/deploy/rehearse.sh snapshot stock
fork/deploy/rehearse.sh backup predeploy                 # 2. pg_dump -Fc + attachments and agent-knowledge volumes
fork/deploy/rehearse.sh custom v0.22.0-custom.1-local    # 3. coolify/production.yml: migrate runs 131 -> f000 -> f001
fork/deploy/rehearse.sh snapshot custom1 && fork/deploy/rehearse.sh compare custom1
fork/deploy/rehearse.sh stock 0.22.0                     # 4. old tag without downgrade: migrate fails, nothing starts
fork/deploy/rehearse.sh custom v0.22.0-custom.1-local    # 5. rollback A
fork/deploy/rehearse.sh alembic downgrade fork@f000 && fork/deploy/rehearse.sh alembic downgrade fork@f000-1
fork/deploy/rehearse.sh stock 0.22.0 && fork/deploy/rehearse.sh snapshot rollback-a && fork/deploy/rehearse.sh compare rollback-a
fork/deploy/rehearse.sh restore predeploy                # 7. rollback B (after upgrading again), then stock
fork/deploy/rehearse.sh down
```

Results: after the upgrade, every one of 70 tables had the same rows and checksum (upstream columns), REST accounts
and Cash Flow equal, the attachment byte-identical, a login token issued on stock still accepted (the generated
`SECRET_KEY` lives in the database and survived), fork features answered, the bundle carried
`v0.22.0-custom.1`. Old tag without downgrade: `Can't locate revision identified by 'f001'`, every service left in
`Created`, API unreachable. Rollback A: `f001 -> f000 -> 131`, stock started, data equal; a transaction entered on
the custom release survived it, the F-001 switch set on it did not (its column is dropped). Rollback B: database and
volumes equal to the backup, the entry made after the deploy gone, as expected. The staging file came up with every
health check healthy.

The `v0.23.0-custom.3` rehearsal (main `ba99bb3f`, published `v0.23.0-custom.2` images, then local images of
`.3`): `migrate` ran `f004 -> f005 -> f006 -> f007` and exited 0; every table equal, the attachment equal, a login
token from `.2` still accepted. The only REST difference is the new Cash Flow figure `overdueExpenses` (198.20,
with each category's part in the composition): starting, income, expenses and ending balance unchanged (the
ending already counted those rows; `.3` shows them apart). Rollback A (`downgrade fork@f004`, then `.2`) and
Rollback B (restore the pre-deploy dump, then `.2`): every table, REST figure and the attachment equal to `.2`.
The read-only list in Rollback A ran on the `.3` schema. Log: the release pull request.

The `v0.23.0-custom.4` record (upgrade from `v0.23.0-custom.3`; heads `135` and `f010`): `migrate` logs three
`Running upgrade` lines, `f007 -> f008` (account icon and color), `f008 -> f009` (installment settlement:
`settled_at` and `known_total` on `recognized_installment_series`, the table `suppressed_detected_patterns`) and
`f009 -> f010` (`provision_include_group` on `recurring_transactions`). All additive and nullable, no data
rewritten, none commits on its own. Rollback A: `alembic downgrade fork@f007`, then the `v0.23.0-custom.3` images.
Rollback B: the pre-deploy dump. The rehearsal of this release is recorded in its release pull request, not here.

The `v0.28.0-custom.1` rehearsal (published `v0.23.0-custom.10` images, then the published `v0.28.0-custom.1`; the
rehearsal seed and the staging seed): `migrate` ran 36 upgrades, `135` to `171`, and exited 0. Of 81 tables only
`categories` and `category_groups` changed (`source_key` filled in); balances, available balance, Cash Flow with and
without budgets, the 90-day forecast and the overdue list of the staging workspaces were equal, the attachment too.
A card's `open_bill_total`, empty before, now holds the open bill. A token issued on custom.10 is refused, so everyone
signs in once. Rollback B (the pre-deploy dump and volumes, then the custom.10 images): every table, REST figure and
the attachment equal to the start. `trial_upgrade.sh` on the same dump: `TRIAL OK`; on a cut-short dump it stops
and leaves nothing behind.

## Coolify

Production today (Matheus, 2026-11-26): a Coolify Service with a pasted compose ("Edit Compose File"), on Coolify's
own host, with sub-resources `migrate`, `backend`, `frontend`, `celery-worker`, `celery-beat`, `mcp-server`, `db`,
`redis`; no plugin services; status "Running (no healthcheck)". Never create a new resource for production: a new
resource starts on new, empty volumes. Production is always that Service, edited in place.

### Production check (read-only, before the first change and before every deploy)

Production's starting point is read, never assumed: not `v0.22.0`, not whatever `latest` means today. Nothing
here writes: no Save, no Redeploy, no Restart. The output prints no host name, container name or variable value.

1. Service > Edit Compose File: note every `image:` line, `migrate`'s `command:` and whether `mcp-server` has a
   `profiles:` line. Close without saving.
2. Coolify > Terminal > the server (or SSH), with `U` the Service's UUID from its Coolify URL:

```bash
U=<service uuid>
ids=$(docker ps -aq --filter "label=com.docker.compose.project=$U"); how=label
[ -n "$ids" ] || { ids=$(docker ps -aq --filter "name=$U"); how=name; }
echo "found by $how: $(echo $ids | wc -w) containers"
for id in $ids; do
  img=$(docker inspect -f '{{.Image}}' "$id")
  docker inspect -f '{{index .Config.Labels "com.docker.compose.service"}} | {{.Config.Image}} | {{.State.Status}} exit={{.State.ExitCode}}' "$id"
  docker image inspect -f '    id={{.Id}} digest={{join .RepoDigests ","}} {{with .Config.Labels}}version={{index . "org.opencontainers.image.version"}} revision={{index . "org.opencontainers.image.revision"}}{{end}}' "$img" 2>/dev/null || echo "    id=$img (image no longer on disk)"
done
c() { for id in $ids; do [ "$(docker inspect -f '{{index .Config.Labels "com.docker.compose.service"}}' "$id")" = "$1" ] && echo "$id"; done; }
docker exec "$(c db)" psql -U postgres -d securo -Atc 'select version_num from alembic_version order by 1'
docker exec "$(c db)" psql -U postgres -d securo -Atc 'select count(*) from users'
docker logs --tail 15 "$(c migrate)" 2>&1 | grep -E 'Running upgrade|Error' || echo "(no migration lines)"
```

Not `alembic heads` or `alembic current` here: both load the app, which creates the instance secret when none is
stored (found in the #40 review). The heads come from the image's `version=` and the release record instead.
If `found by name` is printed, this Coolify does not label containers with the UUID: the label filters in the
blocks below find nothing there, so use the containers' names (`docker ps --format '{{.Names}}' | grep "$U"`).

How to read it:

- `id=` is the image a container really runs; the reference before it (`latest`, `0.22.0`) is only what it was
  started from, and a `latest` pulled again since can point elsewhere. `migrate`, `backend`, `celery-worker`,
  `celery-beat` and `mcp-server` must show the same `id=`. Different ids: stop and ask, do not deploy over it.
- `version=` is the upstream (or custom) version of that image; upstream and our images both carry it.
- The user count: above 0 means the Service is on the volume that holds the data.
- The `alembic_version` rows, against the heads of each version: upstream `124` = v0.21.0, `131` = v0.22.0,
  `135` = v0.23.0; a custom release's heads are in its record (`v0.22.0-custom.4`: `f004`; on v0.23.0 two rows,
  `135` and the fork head).

| What the check shows | Meaning | Next |
| --- | --- | --- |
| one row `131`, every backend service `version=0.22.0`, same `id=` | stock v0.22.0, as the first custom release expects | go on with the steps below |
| the rows are the heads of the custom release every backend service runs (`version=v0.22.0-custom.4` and `f004`; a `v0.23.0` release: `135` and its fork head) | production on that custom release | go on with the next release's upgrade |
| rows `135` and `f007`, every backend service `version=v0.23.0-custom.3`, same `id=` | production on `v0.23.0-custom.3` | go on with the `v0.23.0-custom.4` upgrade (`migrate` runs `f007 -> f008 -> f009 -> f010`) |
| one row `135`, `version=0.23.0` | stock v0.23.0 | wait for a `v0.23.0-custom.<n>` release; a `v0.22.0` custom image refuses this database (`Can't locate revision identified by '135'`, rehearsed) |
| the row is the head of `version=`, but neither of the above | another stock version | stop and ask: no custom release has that base |
| the row does not match `version=` (for example `135` with `0.22.0` images) | the database was migrated by a newer image than the one running now | stop and ask; do not deploy anything |
| two rows that are not a custom release's heads, or a row that is no head listed here | a partial or foreign migration | stop and ask; see Recovery by database state |
| users `0` | the Service is not on production's data | stop and ask; deploy nothing |

### Before the first change (a look, no edits)

1. Open the Service > Edit Compose File, copy the whole compose into a private file on your machine,
   `~/securo-compose-before.yml` (it holds variable names, not their values; keep it out of repositories and
   chats anyway). It is the stock rollback, so pin it: where its `image:` lines say `:latest`, change them in
   that copy to the `version=` the production check printed (for example `:0.22.0`). Never pin a version
   other than the one running: an older image refuses the database, a newer one migrates it further.
2. Compare it with upstream's of that version, in this repository: `diff -u <(git show
   v0.22.0:docker-compose.prod.yml) ~/securo-compose-before.yml`. Edits of your own (pinned tags, a removed
   `profiles:` line, ports, labels) stay as they are. The lines to change are the ones this prints:
   `grep -nE 'image: ghcr.io/securo-finance/|upgrade head' ~/securo-compose-before.yml`.
3. The production check above passed its first row.
4. MCP runs today: if `mcp-server` in that file still has `profiles: [agents]`, this Coolify starts profiled
   services anyway; either way leave that line as it is.
5. The CPU, only if single-architecture builds ever matter: over SSH `uname -m` (`x86_64` is amd64, `aarch64`
   arm64). Releases build both.
6. The Service's UUID (in its Coolify URL) is `U` in the SSH commands below.

### Staging (a new Service, synthetic data only)

1. Project > + New > Docker Compose Empty, paste `fork/deploy/coolify/staging.yml`, Save.
2. Environment Variables (Coolify lists `SECURO_CUSTOM_TAG` as required and will not deploy without it), all new
   values, nothing copied from production: `SECURO_CUSTOM_TAG=<version>`, `POSTGRES_PASSWORD`
   (`openssl rand -hex 24`), `SECRET_KEY` (`openssl rand -hex 32`), `AGENTS_ENABLED=true`,
   `FRONTEND_URL=https://<staging domain>`, and if the Traefik labels are used:
   `TRAEFIK_RESOURCE_NAME=securo-staging` (must differ from production's).
3. Domain: the `frontend` sub-resource, `https://<staging domain>`, port 8080. Deploy.
4. First account, synthetic data and the acceptance checks: `STAGING.md` (the setup screen creates the first
   account, so registration stays off).
5. Verify as below, plus every sub-resource healthy (staging has health checks on all but `celery-beat`).

Alternative for staging: a Git-based Docker Compose application, public repository
`https://github.com/delarosa1312/securo-custom`, branch `main`, Docker Compose Location
`/fork/deploy/coolify/staging.yml`; it re-reads the file on each deploy.

### Production deploy (the existing Service, edited in place)

1. Backup (next section). Do not continue without a dump that passed its check.
2. Note three numbers on the dashboard (available balance, net worth, this month's spending) and open one
   attachment, to compare afterwards.
3. Edit Compose File, change only the lines step 2 of "Before the first change" printed, keeping every service and
   volume name:
   - every `image: ghcr.io/securo-finance/securo-backend:<tag>` (the `x-backend-base` anchor, which `migrate`,
     `backend`, `celery-worker`, `celery-beat` and `mcp-server` share, plus any service that names the image
     itself) becomes `image: ghcr.io/delarosa1312/securo-backend:${SECURO_CUSTOM_TAG:?}`;
   - `image: ghcr.io/securo-finance/securo-frontend:<tag>` becomes
     `image: ghcr.io/delarosa1312/securo-frontend:${SECURO_CUSTOM_TAG:?}`;
   - in `migrate`, `command: upgrade head` becomes `command: upgrade heads` (needed from the first upstream sync on).
   Save. If your file was identical to upstream's in step 2, pasting `fork/deploy/coolify/production.yml` instead
   is equivalent (it leaves out the plugin services, which production does not run).
4. Environment Variables: set `SECURO_CUSTOM_TAG=<version>` (the release chosen, for example
   `v0.22.0-custom.4`). Change nothing else: not `SECRET_KEY`, `AGENTS_MCP_JWT_SECRET`, `POSTGRES_PASSWORD`, the
   domain, the OIDC, storage or MCP settings.
5. Deploy (Redeploy). The running app stops here: Compose replaces the containers, and the new ones wait for
   `migrate`. Each sub-resource row shows `ghcr.io/delarosa1312/...:<version>`. In Logs, `migrate` shows one
   `Running upgrade` line per migration of the release record (for `v0.22.0-custom.4` from stock: `131 -> f000`
   up to `f003 -> f004`) and exits 0; then every other service starts.
6. Verify (below). If `migrate` fails or never finishes, or anything else is wrong: Recovery by database state.
   Do not change the image tag back before reading `alembic_version`.

### Verify

- Every sub-resource running (`migrate` exited 0); `backend` healthy.
- Terminal > `backend` > `alembic current` prints the heads in the release record, each with `(head)`
  (`v0.22.0-custom.4`: `f004 (head)`).
- The sidebar shows the release version. You are still logged in (existing sessions survive).
- The three dashboard numbers are unchanged; the attachment opens. They are posted figures; projected ones (month
  end, Cash Flow, calendar) can move when the release record says a projection rule changed (`v0.23.0-custom.3`:
  recurring occurrences overdue and never recorded now count from tomorrow, so look at Recurring > Overdue).
- An external MCP client (Claude Desktop, n8n) still connects with its existing token.
- The release's features: the release record lists them; open each new screen once.

## Backups

On the Coolify host over SSH, right before every production deploy. The dump holds everything in the database,
password hashes and the instance secrets included: keep it private (`umask 077`), on the host and on your own
machine, never in a repository or a chat. Every check below must print its `ok`; if one does not, stop.

```bash
umask 077
U=<service uuid>
mkdir -p ~/securo-backups && cd ~/securo-backups
c() { docker ps -q --filter "label=com.docker.compose.project=$U" --filter "label=com.docker.compose.service=$1"; }
docker ps --filter "label=com.docker.compose.project=$U" --format '{{.Label "com.docker.compose.service"}}  {{.Names}}'
DB=$(c db)
docker exec "$DB" psql -U postgres -d securo -Atc 'select version_num from alembic_version order by 1'   # write these down: the old heads
F=securo-$(date +%Y%m%d-%H%M)-before-<version>
docker exec "$DB" pg_dump -U postgres -Fc securo > "$F.dump" && echo "dump ok"
docker exec -i "$DB" pg_restore -f /dev/null < "$F.dump" && echo "dump reads to the end"
for v in attachments agent_knowledge; do
  vol=$(docker volume ls -q --filter "label=com.docker.compose.project=$U" | grep "_$v\$")
  [ -n "$vol" ] || { echo "no $v volume"; continue; }
  docker run --rm -v "$vol:/src:ro" --entrypoint tar pgvector/pgvector:pg16 -C /src -czf - . > "$F-$v.tgz" &&
    gzip -t "$F-$v.tgz" && tar -tzf "$F-$v.tgz" > /dev/null && echo "$v ok"
done
ls -l "$F"*
```

`dump reads to the end` reads every data block, so a dump cut short (a full disk, a dropped connection) fails
there; a count of the dump's table list would not catch that. If the first `docker ps` lists nothing, this
Coolify does not use the UUID as the Compose project name: find the containers with
`docker ps --format '{{.Names}}' | grep "$U"` and the volumes with `docker volume ls | grep "$U"`, and use those
names instead of the filters. Then copy the files to your machine (`scp`). `pgdata` itself is not copied: the
dump is the database backup. `agent_embedding_models` is a download cache and needs no backup.

Where attachments live: the `backend` sub-resource's Persistent Storage tab lists an `attachments` volume when
they are stored locally; the loop above copies it. To see the storage setting without printing any other value:
`docker exec $(c backend) sh -c 'echo "${STORAGE_PROVIDER:-local}"'` prints `local` (the volume holds them) or
`s3` (they are in the bucket, which a deploy does not touch; `no attachments volume` is then expected).

Second and third lines, not the rollback path: Coolify's scheduled backups of the `db` component (PostgreSQL in a
compose resource is supported; it reads `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`), and Securo's managed
backup (a ZIP per workspace: about 45 workspace tables and attachments; no users, instance settings, secrets or
agent data, no migration revision). New fork tables that carry `workspace_id` must be added to upstream's backup
coverage list, so managed backups keep including our data.

## Recovery by database state

How a run behaves (rehearsed in #40 on synthetic data, released images): `backend/alembic/env.py` sets no
`transaction_per_migration`, so `alembic upgrade heads` is one transaction for the whole run, upstream's line and
ours together. A failure anywhere rolls all of it back. A migration that commits on its own (`autocommit_block`,
`CREATE INDEX CONCURRENTLY`) is the one exception: everything before it stays. No upstream migration up to
v0.23.0 and no fork migration up to `f010` does that; a release record says so if one ever does. A failed or
stopped `migrate` still leaves the app down: Compose replaced the containers when the deploy started, and the new
ones wait for `migrate`.

When a deploy fails, hangs or looks wrong, read the state first, read-only, on the server (Coolify > Terminal or
SSH). Never change the image tag back before this.

```bash
U=<service uuid>
s() { docker ps -aq --filter "label=com.docker.compose.project=$U" --filter "label=com.docker.compose.service=$1"; }
docker exec "$(s db)" psql -U postgres -d securo -Atc 'select version_num from alembic_version order by 1'
docker ps -a --filter "label=com.docker.compose.project=$U" --format '{{.Label "com.docker.compose.service"}} | {{.Image}} | {{.Status}}'
docker exec "$(s db)" psql -U postgres -d securo -Atc 'select count(*) from users'
L=~/securo-migrate-$(date +%Y%m%d-%H%M).log; docker logs "$(s migrate)" > "$L" 2>&1; grep -E 'Running|Error|FAILED' "$L" | tail -20
docker exec "$(s db)" psql -U postgres -d securo -Atc "select pid, state, wait_event_type, now() - xact_start, left(query, 60) from pg_stat_activity where datname = 'securo' and pid <> pg_backend_pid()"
```

The full `migrate` log is saved first because any Redeploy recreates the container and loses it. Old heads:
what the backup printed before the deploy. New heads: the release record's.

| `alembic_version` shows | `migrate` | What happened | Next |
| --- | --- | --- | --- |
| the old heads | exited with an error, other services `Created` | nothing was applied (rehearsed: a failure after `f001`, and one in upstream's `134` with two heads, both left the database identical) | put the previous images back (previous tag, or the pinned stock compose), Redeploy, Verify; read the error in `migrate`'s log before trying again |
| the old heads | still running, the last query shows a `Lock` wait or a long statement | the run is waiting or working | wait; do not stop it |
| the old heads | killed or gone (cancelled deploy, host restart) | the run's transaction is rolled back, but PostgreSQL can keep it and its locks until its current statement ends (rehearsed: the next run waited about 28 s, then finished normally) | when the last query no longer shows the old run, Redeploy (a new `migrate` starts over), or put the previous images back |
| the new heads, but the user count is `0` | exited 0 | `migrate` built a new schema on an empty volume (rehearsed: it exits 0 and records the heads); production's data is not attached | stop and ask; no rollback, nothing to restore into this database |
| the new heads | exited 0 | the migration is done; the problem is elsewhere | fix forward, or Rollback A (keeps entries) or B; never the previous tag alone |
| `f000` (or `135` and `f000`), or the old heads, during a Rollback A | exited 0 earlier | a Rollback A stopped between its commands (each downgrade is one transaction: a failed one leaves the revision it started from); the fork data is already gone | finish it: run the remaining downgrade, then its step 2. Going back up with `alembic upgrade heads` recreates the fork columns and tables empty (switches back on, estimate settings gone, transfer schedules without a destination run as one-sided debits, trashed schedules show as paused); if that data must come back, Rollback B instead (it loses the entries since the deploy) |
| a revision between: on the way from old to new, not one of the new heads (for example `f001` when the record says `f004`), or one line moved and the other not | exited with an error | a migration committed on its own, then a later step failed; objects of the failed step can exist without being recorded (rehearsed: `f001` plus an index from the failing step) | stop and ask; the way out is Rollback B. Neither a new `migrate` nor a downgrade knows about the half-made objects |
| a revision the running images do not know (fork heads with stock images; `135` with `0.22.0` images) | `Can't locate revision identified by ...`, others `Created` | an older tag was put back after a successful migration; the database is fine (rehearsed) | put the release's tag back, Redeploy, then Rollback A or B |
| nothing, `relation "alembic_version" does not exist`, or `database "securo" does not exist` | any | the Service is on a new, empty volume: a new resource or a renamed volume | stop and ask; production's data is not in this database; do not let `migrate` run on it |
| more rows than the old or new heads, or rows from different releases | any | a foreign or manual migration | stop and ask |

## Rollback

Reverting the tag alone does not work once a migration ran: the old image's `migrate` stops on the unknown fork
revision and nothing starts (rehearsed). If that happens, put the new tag back, redeploy, then roll back properly.
The release record says which rollback applies and gives the exact commands; its "previous release" is the
previous custom release, so for production's first custom release the previous images are the pinned stock
compose and the commands are the return to stock below.

### A: downgrade the fork line, then the previous images (keeps data entered since the deploy)

Only when the release record offers it: the release brought no upstream migration, and for a return to stock
upstream's line is still where the fork root was added. Rehearsed (#40): back to stock `v0.22.0` from
`v0.22.0-custom.4`, back to stock `v0.23.0` from a two-head database (`135` and `f004`, with the migration files
of the `v0.23.0` sync, #25), and from `v0.22.0-custom.4` to stock `v0.23.0` (downgrade to `131`, then stock `v0.23.0`'s
`migrate` runs `132` to `135`); every row entered after the deploy stayed. Not by downgrade: from a `v0.23.0`
custom release back to stock `v0.22.0` (it would undo upstream's `132` to `135` and their data): Rollback B.

What a return to stock loses or changes:

- Gone with their columns and tables: the per-account "include in available balance" switches, the spending
  estimate settings and exclusions, the occurrence ledger, recurring transfer destinations.
- Stock misreads three kinds of rows (rehearsed with stock's own recurring generator): an active recurring
  transfer becomes a plain monthly debit on its source account, with no credit on the destination; a date after
  a schedule's next due date that was skipped, or recorded or edited ahead, on the custom release is written
  again by stock when it comes due (a recorded one then shows twice); a schedule in the trash shows as Inactive.
  Transfer pairs written before the rollback stay correct.

Before step 1, with the custom release still running, list those rows (read-only; `s` as in Recovery by database
state):

```bash
docker exec "$(s db)" psql -U postgres -d securo -Atc "
select 'transfer', r.description, r.next_occurrence::text from recurring_transactions r
  where r.destination_account_id is not null and r.is_active and r.deleted_at is null
union all select 'future ' || o.state, r.description, o.occurrence_date::text from recurring_occurrences o
  join recurring_transactions r on r.id = o.recurring_transaction_id where o.occurrence_date >= r.next_occurrence
union all select 'trashed', r.description, r.deleted_at::date::text from recurring_transactions r
  where r.deleted_at is not null order by 1, 3"
```

In the custom app, switch off each `transfer` schedule (rehearsed: stock then wrote nothing for it; record those
transfers by hand in stock). After the return, delete the row stock writes on each `future ...` date (skipped,
generated or overridden), and delete `trashed` schedules in stock if they should not show. Nothing listed:
nothing to do.

To keep a transfer running in stock, which has no recurring transfers: two schedules with the same amount, day
and frequency, from the switched-off schedule's next date: a debit on the source account and a credit on the
destination, both in a category with "Treat as transfer" switched on (Categories, edit), so stock's reports
count them neither as spending nor as income. The two rows stock writes each month are not linked as one
transfer; balances stay right. Or enter each month's transfer by hand as a transfer, which links the pair.

Back to an earlier custom release (from `v0.23.0-custom.4` to `.3`: `alembic downgrade fork@f007`; from
`v0.23.0-custom.3` to `.2`: `alembic downgrade fork@f004`), what goes with `f008` to `f010`:

- `f010`, the provision group scope: a provision with "include the group" on counts the exact category only again,
  so its projected remainder grows by what the group's other categories spent.
- `f009`, installment settlement: a settled purchase loses its settled state and known total, so parcels the
  previous release infers for it may return; every stopped detected payment (suppressed pattern) comes back as a
  suggestion.
- `f008`, account icon and color: dropped, cosmetic; accounts show the type default again.

Before step 1, with `v0.23.0-custom.4` still running, list them (read-only):

```bash
docker exec "$(s db)" psql -U postgres -d securo -Atc "
select 'group provision', r.description, r.frequency::text from recurring_transactions r
  where r.is_provision and r.provision_include_group and r.deleted_at is null
union all select 'settled purchase', count(*)::text, '' from recognized_installment_series
  where settled_at is not null
union all select 'stopped payment', p.normalized_key, p.direction from suppressed_detected_patterns p
union all select 'account look', a.name, coalesce(a.icon, '') || ' ' || coalesce(a.color, '') from accounts a
  where a.icon is not null or a.color is not null
order by 1, 2"
```

In the app first: for each `group provision`, note its amount and category group; after the return, adjust the
amount for what its group would have counted, or pause it. For each `settled purchase`, note it: after the return,
cancel the parcels the previous release infers (Transactions, the purchase, delete the pending ones). For each
`stopped payment`, dismiss the suggestion again after the return. `account look` needs nothing. Nothing listed:
nothing to do.

Back to an earlier custom release (from `v0.23.0-custom.3` to `.2`: `alembic downgrade fork@f004`), what goes
with `f005` to `f007`:

- `f007`, the Provision switch: a provision becomes an ordinary schedule. The previous release counts its full amount
  in every projection and, if the schedule generates by itself, writes the full amount on each due date.
- `f006`, Repeat every N: an every-N schedule repeats every period (every 2 months becomes monthly).
- `f005`, recognized installment purchases: each goes back to separate rows (its four installment fields cleared).
  After a later upgrade, recognize them again, one confirmation per purchase.

Before step 1, with `v0.23.0-custom.3` still running, list them (read-only):

```bash
docker exec "$(s db)" psql -U postgres -d securo -Atc "
select 'provision', r.description, r.frequency::text from recurring_transactions r
  where r.is_provision and r.is_active and r.deleted_at is null
union all select 'every ' || r.interval, r.description, r.frequency::text from recurring_transactions r
  where r.interval > 1 and r.is_active and r.deleted_at is null
union all select 'recognized purchases', count(*)::text, '' from recognized_installment_series where undone_at is null
order by 1, 2"
```

In the app, pause each `provision` and `every N` schedule (Recurring > the schedule > Pause) and note it, so the
previous release writes and projects nothing for it; set them up again after a later upgrade.

1. With the new release still running, in any running container of its backend image (Terminal > `backend`; if
   the backend is the part that fails, `celery-worker` or `mcp-server`, which share the image), the commands of the
   release record; back to stock from any custom release:
   `alembic downgrade fork@f000` then `alembic downgrade fork@f000-1` (removes the empty fork root, leaving
   upstream's line as it was: `131` on a `v0.22.0` release, `135` on a `v0.23.0` one). Always with `fork@`: a bare
   `f000-1` also undoes upstream migrations newer than `131` (rehearsed on two heads: `135` to `132` went too),
   and `fork@base` walks into upstream's line (D-003; Alembic plans it down to upstream's first migration,
   the whole schema). `alembic current` must then show the previous release's heads. Over SSH instead
   of the Terminal: `docker exec $(c celery-worker) alembic downgrade fork@f000`, with `c` from the Backups
   section. No container of the release image running at all: stop and ask (Rollback B does not need one).
2. Right away (the running new images now see a schema without their columns): previous custom release: set
   `SECURO_CUSTOM_TAG` to it and Redeploy; back to stock: Edit Compose File, paste your pinned private copy of the
   stock compose, Save, remove `SECURO_CUSTOM_TAG`, Redeploy.
3. Verify; `migrate` exits 0 with nothing to do.

### B: restore the pre-deploy dump (anything entered after the dump is lost)

Over SSH, in `~/securo-backups`, in three parts pasted one at a time into the same terminal (after a new login,
paste part 1's first three lines again: `U`, `F`, `cd` and the two functions). Each part runs in `( ... )` and
stops at the first failure with a `STOP:` line saying where it stopped and what is live. Part 1 changes nothing
live: the app keeps running while the dump is restored into a side database. Part 2 stops the app and swaps the
databases. Part 3 keeps a copy of the live volumes, then restores the backup's. The app is down from part 2 until
the Redeploy after part 3. Rehearsed (#40) on a Compose
project shaped like the Coolify Service, the parts pasted as written: the database and both volumes came back
equal to the backup; a wrong file name, a leftover database, part 2 without part 1 or without `F`, and part 3
before part 2 each stopped before anything live changed; the undo brought back the database and both volumes
from before the rollback.

Part 1, check and restore aside (the app keeps running):

```bash
umask 077; U=<service uuid>; F=<the backup name, without .dump>; cd ~/securo-backups
c() { docker ps -q --filter "label=com.docker.compose.project=$U" --filter "label=com.docker.compose.service=$1"; }
vol() { docker volume ls -q --filter "label=com.docker.compose.project=$U" | grep "_$1\$"; }
(
  DB=$(c db); [ -n "$DB" ] || { echo "STOP: no running db container"; exit 1; }
  [ -s "$F.dump" ] || { echo "STOP: no $F.dump in $(pwd)"; exit 1; }
  left=$(docker exec "$DB" psql -U postgres -Atc "select string_agg(datname, ' ') from pg_database where datname in ('securo_restore', 'securo_before_rollback')")
  [ -z "$left" ] || { echo "STOP: leftover database: $left (see below); nothing changed"; exit 1; }
  docker exec -i "$DB" pg_restore -f /dev/null < "$F.dump" || { echo "STOP: dump unreadable; nothing changed"; exit 1; }
  for v in attachments agent_knowledge; do
    [ -e "$F-$v.tgz" ] || { echo "no $v archive: volume will be left as is"; continue; }
    { gzip -t "$F-$v.tgz" && tar -tzf "$F-$v.tgz" > /dev/null; } || { echo "STOP: $v archive unreadable; nothing changed"; exit 1; }
    [ -n "$(vol $v)" ] || { echo "STOP: no $v volume; nothing changed"; exit 1; }
  done
  docker exec "$DB" createdb -U postgres securo_restore || { echo "STOP: createdb failed; nothing changed"; exit 1; }
  docker exec -i "$DB" pg_restore -U postgres -d securo_restore --exit-on-error < "$F.dump" ||
    { docker exec "$DB" dropdb -U postgres securo_restore; echo "STOP: restore failed, side copy dropped; nothing changed"; exit 1; }
  echo "PART 1 OK: side copy at $(docker exec "$DB" psql -U postgres -d securo_restore -Atc 'select string_agg(version_num, $$,$$) from alembic_version') with $(docker exec "$DB" psql -U postgres -d securo_restore -Atc 'select count(*) from users') users; production untouched"
)
```

Only after `PART 1 OK`, part 2, swap (the app goes down):

```bash
(
  [ -s "$F.dump" ] || { echo "STOP: F not set or $F.dump not in $(pwd); nothing changed"; exit 1; }
  DB=$(c db); [ -n "$DB" ] || { echo "STOP: no running db container"; exit 1; }
  n=$(docker exec "$DB" psql -U postgres -Atc "select count(*) filter (where datname = 'securo_restore') || ' ' || count(*) filter (where datname = 'securo_before_rollback') from pg_database")
  [ "$n" = "1 0" ] || { echo "STOP: run part 1 first (side copy, leftover: $n); nothing changed"; exit 1; }
  for s in frontend mcp-server celery-beat celery-worker backend; do
    id=$(c $s); [ -z "$id" ] || docker stop "$id" > /dev/null || { echo "STOP: could not stop $s; database unchanged; Redeploy"; exit 1; }
  done
  up=$(docker ps --filter "label=com.docker.compose.project=$U" --format '{{.Label "com.docker.compose.service"}}' | sort | tr '\n' ' ')
  [ "$up" = "db redis " ] || { echo "STOP: still running: $up; database unchanged; Redeploy"; exit 1; }
  docker exec "$DB" psql -U postgres -d postgres -v ON_ERROR_STOP=1 -q \
    -c "select pg_terminate_backend(pid) from pg_stat_activity where datname = 'securo' and pid <> pg_backend_pid()" \
    -c 'alter database securo rename to securo_before_rollback; alter database securo_restore rename to securo' > /dev/null ||
    { echo "STOP: swap failed; database unchanged; Redeploy"; exit 1; }
  echo "PART 2 OK: live database now the backup's, at $(docker exec "$DB" psql -U postgres -d securo -Atc 'select string_agg(version_num, $$,$$) from alembic_version')"
)
```

Part 3, volumes (only after `PART 2 OK`; if it stops, fix the cause and paste it again: a copy already kept is
not overwritten):

```bash
(
  [ -s "$F.dump" ] || { echo "STOP: F not set or $F.dump not in $(pwd); volumes unchanged"; exit 1; }
  DB=$(c db); [ -n "$DB" ] || { echo "STOP: no running db container"; exit 1; }
  [ "$(docker exec "$DB" psql -U postgres -Atc "select count(*) from pg_database where datname = 'securo_before_rollback'")" = 1 ] ||
    { echo "STOP: no swap done (part 2); volumes unchanged"; exit 1; }
  for v in attachments agent_knowledge; do
    [ -e "$F-$v.tgz" ] || { echo "no $v archive: volume left as is"; continue; }
    [ -n "$(vol $v)" ] || { echo "STOP: no $v volume"; exit 1; }
    if [ ! -s "$F-$v-before-rollback.tgz" ]; then
      docker run --rm -v "$(vol $v):/src:ro" --entrypoint tar pgvector/pgvector:pg16 -C /src -czf - . > "$F-$v-before-rollback.tgz" &&
        gzip -t "$F-$v-before-rollback.tgz" || { rm -f "$F-$v-before-rollback.tgz"; echo "STOP: could not keep a copy of $v; $v unchanged"; exit 1; }
    fi
    docker run --rm -i -v "$(vol $v):/dst" --entrypoint sh pgvector/pgvector:pg16 -c 'find /dst -mindepth 1 -delete && tar -C /dst -xzf -' < "$F-$v.tgz" ||
      { echo "STOP: $v not restored (its live copy is in $F-$v-before-rollback.tgz); paste part 3 again"; exit 1; }
    echo "$v restored"
  done
  echo "PART 3 OK"
)
```

After `PART 3 OK`: in Coolify, put back the previous images (previous tag, or the pinned stock compose) and
Redeploy. Verify against the numbers noted before the deploy. Keep `securo_before_rollback` and the
`-before-rollback.tgz` files until you are sure, then `docker exec "$(c db)" dropdb -U postgres
securo_before_rollback`.

A leftover from an earlier rollback stops part 1. Look at it before removing it: `securo_restore` is a side copy
from an unfinished part 1 (`dropdb` it); `securo_before_rollback` is the live database from before an earlier
rollback (drop it only once that rollback is settled).

Undo after the swap, back to the database and volumes from before the rollback: stop the app as in part 2, then

```bash
(
  DB=$(c db); [ -n "$DB" ] || { echo "STOP: no running db container"; exit 1; }
  docker exec "$DB" psql -U postgres -d postgres -v ON_ERROR_STOP=1 -q \
    -c "select pg_terminate_backend(pid) from pg_stat_activity where datname = 'securo' and pid <> pg_backend_pid()" \
    -c 'alter database securo rename to securo_from_backup; alter database securo_before_rollback rename to securo' > /dev/null ||
    { echo "STOP: rename failed; nothing changed"; exit 1; }
  echo "database back"
  for v in attachments agent_knowledge; do
    [ -s "$F-$v-before-rollback.tgz" ] || { echo "no kept copy of $v: left as is"; continue; }
    docker run --rm -i -v "$(vol $v):/dst" --entrypoint sh pgvector/pgvector:pg16 -c 'find /dst -mindepth 1 -delete && tar -C /dst -xzf -' < "$F-$v-before-rollback.tgz" ||
      { echo "STOP: $v not put back; paste the undo's loop again in ( ... )"; exit 1; }
    echo "$v back"
  done
  echo "UNDO OK"
)
```

and Redeploy the images that ran before the rollback.

## Repair: primary currency per workspace (#151, D-048)

Data stamped before the per-workspace currency can hold values from a currency switch in another workspace and
transfer legs revalued on their own. The repair is a command, never a migration, and it writes nothing unless told to.

```bash
# Dry run, safe to run anywhere: lists every user and workspace and what a restamp would change.
docker compose exec backend python -m app.cli repair-workspace-currency
# Preview what naming a workspace's currency would change (still nothing written):
docker compose exec backend python -m app.cli repair-workspace-currency --set <WORKSPACE_ID>=<CUR> --set <OTHER_ID>=<CUR>
# Apply, only the named workspaces, one transaction per user:
docker compose exec backend python -m app.cli repair-workspace-currency --set <WORKSPACE_ID>=<CUR> --set <OTHER_ID>=<CUR> --apply
```

Per user and workspace it prints the currency resolved now, the workspace's `default_currency`, the rows and recurring
and asset values that would change, the transfer pairs restored, the sum of `amount_primary` before and after, and the
unconverted rows (no stored rate, left NULL rather than wrong). `--set` records the workspace's currency for its members
and never infers one; `--apply` needs at least one `--set` and leaves every other workspace alone. A second `--apply` changes
nothing. Native amounts, `amount_account`, typed conversions and manual rates are never written.

Production: take a backup first (see Backups), run the dry run, read the output with the owner, name each workspace's
currency with `--set`, check the preview, and apply only on the owner's yes. After it, changing a currency in one
workspace cannot touch the other or a transfer's exchanged amount.

## Upgrade checklist (every release)

1. Production check (read-only, Coolify section); read the release record: migrations, which rollback applies,
   patches.
2. Rehearse locally when the release adds a migration (`rehearse.sh`, the steps above, with the previous and the
   new images).
3. Staging: set its `SECURO_CUSTOM_TAG`, Redeploy, Verify, then the checks in `STAGING.md`.
4. Matheus's yes for production.
5. Backup and its check; copy off the host; note the dashboard numbers.
6. Production: `SECURO_CUSTOM_TAG`, Redeploy, Verify.
7. Keep the backup until the next release has run a week.

## What stays untouched

The production database, users, workspaces, transactions, accounts, recurring schedules, attachments, every
volume and its name, every service name, the environment and secrets (`SECRET_KEY`, `AGENTS_MCP_JWT_SECRET`,
`POSTGRES_PASSWORD`, OIDC and provider keys), the domain, the MCP configuration and its issued tokens. No data
migration is repeated; the fork's migrations only add.

## Update banner

The sidebar banner and the update dialog read this fork's latest GitHub release
(`delarosa1312/securo-custom/releases/latest`, Matheus 2026-11-26), so they show only when a newer custom release
exists and link to its release notes. That is why releases are published as non-prereleases. Semver orders them
by upstream base, then by custom number: `v0.22.0-custom.2` above `.1`, `v0.23.0-custom.1` above
`v0.22.0-custom.3`. The dialog's upgrade command is still upstream's (`git pull && docker compose up -d --build`);
on Coolify the upgrade is the checklist above.
