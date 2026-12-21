#!/usr/bin/env bash
# Move the database from the compose's `db` service to another PostgreSQL (the one Coolify manages,
# docs/ops-runbook.md, « Base gérée par Coolify »). Run in the db-backup container, whose PG* variables name the
# current database; the target takes the same user, password and database name on another host.
#
#   migrate.sh rehearse <host>   copy without stopping anything, compare, then empty the target again
#   migrate.sh cutover <host>    stop the writes on the current database, copy, compare row for row
#   migrate.sh reopen            the rollback: accept writes on the current database again (once
#                                POSTGRES_HOST is set, PGHOST=db migrate.sh reopen)
#
# The cutover leaves the current database read-only (the site still reads, every write fails) until the app is
# deployed with POSTGRES_HOST=<host>; it is never dropped, so `reopen` and a deploy with POSTGRES_HOST unset
# bring everything back as it was. Each copy is kept in $BACKUP_DIR/migrate.
set -euo pipefail

mode=${1:?usage: migrate.sh rehearse|cutover <host> | migrate.sh reopen}
export PGDATABASE=${PGDATABASE:-paceforge}
export PGOPTIONS="-c client_min_messages=warning"
source_host=${PGHOST:?PGHOST names the current database}

writes() {  # on|off: whether new sessions on the current database may write
    local readonly=on
    [ "$1" = on ] && readonly=off
    psql -v ON_ERROR_STOP=1 -q -c "set default_transaction_read_only = off" \
        -c "alter database \"$PGDATABASE\" set default_transaction_read_only = $readonly"
}

if [ "$mode" = reopen ]; then
    writes on
    echo "migrate: $PGDATABASE on $source_host accepts writes again"
    exit 0
fi

target=${2:?usage: migrate.sh $mode <host>}
[ "$target" != "$source_host" ] || { echo "migrate: the target is the current database" >&2; exit 1; }
on_target() { PGHOST=$target psql -v ON_ERROR_STOP=1 -At "$@"; }
on_target -c "select 1" > /dev/null
# a target that already holds the base may be the one in use since the switch: never overwrite it unasked
if [ -n "$(on_target -c "select to_regclass('public.alembic_version')")" ] && [ "${MIGRATE_OVERWRITE:-}" != yes ]; then
    echo "migrate: $target already holds a base (MIGRATE_OVERWRITE=yes to replace it)" >&2
    exit 1
fi

if [ "$mode" = cutover ]; then
    writes off
    # the sessions already open keep their own setting: closing them makes the app reconnect read-only
    psql -At -c "select count(pg_terminate_backend(pid)) from pg_stat_activity
                 where datname = current_database() and pid <> pg_backend_pid()" > /dev/null
    echo "migrate: $PGDATABASE on $source_host is read-only from $(date -u +%H:%M:%S) UTC"
    trap 'echo "migrate: FAILED, the current database is still read-only: migrate.sh reopen to undo" >&2' ERR
elif [ "$mode" != rehearse ]; then
    echo "migrate: unknown mode $mode" >&2
    exit 1
fi

dir=${BACKUP_DIR:-/backups}/migrate
mkdir -p "$dir"
dump="$dir/paceforge-$mode-$(date -u +%Y%m%dT%H%M%S).dump"
pg_dump -Fc --no-owner --no-privileges -f "$dump" "$PGDATABASE"
pg_restore --list "$dump" > /dev/null
echo "migrate: $(du -h "$dump" | cut -f1) dumped to $dump"

PGHOST=$target "$(dirname "$0")/restore.sh" "$dump"

tables="select table_name from information_schema.tables where table_schema = 'public' order by 1"
columns="select table_name, column_name, data_type from information_schema.columns where table_schema = 'public' order by 1, 2"
diff <(psql -At -c "$tables") <(on_target -c "$tables")
diff <(psql -At -c "$columns") <(on_target -c "$columns")
revision="select version_num from alembic_version"
[ "$(psql -At -c "$revision")" = "$(on_target -c "$revision")" ]
different=0
rows=0
for table in $(psql -At -c "$tables"); do
    count="select count(*) from \"$table\""
    here=$(psql -At -c "$count")
    there=$(on_target -c "$count")
    rows=$((rows + here))
    if [ "$here" != "$there" ]; then
        echo "migrate: $table, $here rows here and $there on $target"
        different=$((different + 1))
    fi
done
echo "migrate: $(psql -At -c "$tables" | wc -l) tables, $rows rows, $different table(s) with a different count"

if [ "$mode" = rehearse ]; then
    # writes went on during the dump: a few tables may differ by some rows; the cutover allows none
    on_target -q -c "drop schema public cascade" -c "create schema public"
    echo "migrate: rehearsal done, $target emptied again"
else
    [ "$different" = 0 ] || { echo "migrate: the copy differs" >&2; false; }
    trap - ERR
    echo "migrate: cutover copy done at $(date -u +%H:%M:%S) UTC: deploy with POSTGRES_HOST=$target"
fi
