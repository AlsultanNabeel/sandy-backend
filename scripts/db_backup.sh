#!/usr/bin/env bash
# Dump the database to an encrypted archive, and prove the archive restores.
#
# The repository is public, so whatever the backup workflow uploads can be downloaded by
# any signed-in GitHub user. The dump is encrypted on its way out of mongodump: the archive
# is piped straight into gpg, so the plaintext never touches the disk.
#
#   scripts/db_backup.sh dump OUT     needs MONGODB_URI, MONGODB_DB_NAME, BACKUP_PASSPHRASE
#   scripts/db_backup.sh verify IN    needs RESTORE_URI, MONGODB_DB_NAME, BACKUP_PASSPHRASE
#   scripts/db_backup.sh mark         needs MONGODB_URI, MONGODB_DB_NAME
#
# `dump` writes OUT, the encrypted archive, and OUT.docs, how many documents went into it.
# `verify` restores IN into <db>_restore_check on RESTORE_URI, a throwaway server, and fails
# unless every one of those documents came back. A real recovery is in BACKUPS.md. `mark`,
# run only after a verify passed, is the one write to the live database: one row saying when
# the last good backup was (`sandy_monitor`, `_id` backup), which the server's monitor reads.
#
# mongodump, mongorestore and mongosh are taken from PATH (the workflow runs them from the mongo
# image). Nothing here prints a URI or the passphrase.
set -euo pipefail

die() { echo "db_backup: $*" >&2; exit 1; }

need() {
  local name
  for name in "$@"; do
    [ -n "${!name:-}" ] || die "$name is not set"
  done
}

# GitHub masks a secret only as a whole. The cluster's host name is a piece of the URI and
# would show in a connection error, in a log anyone can read.
mask_host() {
  [ -n "${GITHUB_ACTIONS:-}" ] || return 0
  local host="${1#*://}"
  host="${host##*@}"
  host="${host%%/*}"
  host="${host%%\?*}"
  [ -z "$host" ] || echo "::add-mask::$host"
}

passphrase() { printf '%s' "$BACKUP_PASSPHRASE"; }

encrypt() {
  # --compress-algo none: the archive is gzipped already.
  gpg --batch --yes --quiet --pinentry-mode loopback --passphrase-file <(passphrase) \
    --symmetric --cipher-algo AES256 --compress-algo none --output "$1"
}

decrypt() {
  gpg --batch --quiet --pinentry-mode loopback --passphrase-file <(passphrase) --decrypt "$1"
}

# The tools' own errors, without the per-collection lines (names and counts of his data).
show_errors() { grep -iE 'error|fail' "$1" | tail -5 | sed 's/^/  /' >&2 || true; }

LOG="$(mktemp)"
trap 'rm -f "$LOG"' EXIT

cmd_dump() {
  local out="$1" docs
  need MONGODB_URI MONGODB_DB_NAME BACKUP_PASSPHRASE
  mask_host "$MONGODB_URI"
  rm -f "$out" "$out.docs"

  if ! mongodump --uri="$MONGODB_URI" --db="$MONGODB_DB_NAME" --archive --gzip 2>"$LOG" | encrypt "$out"; then
    show_errors "$LOG"
    rm -f "$out"
    die "the dump failed"
  fi

  # mongodump exits 0 on a database that does not exist, so an empty dump is caught here.
  docs="$(awk 'match($0, /\([0-9]+ documents?\)/) { s += substr($0, RSTART + 1) } END { print s + 0 }' "$LOG")"
  if [ "$docs" -eq 0 ]; then
    rm -f "$out"
    die "the dump holds no documents (is MONGODB_DB_NAME right?)"
  fi
  echo "$docs" >"$out.docs"
  echo "db_backup: encrypted dump written to $out"
}

cmd_verify() {
  local in="$1" expected restored failed target
  need RESTORE_URI MONGODB_DB_NAME BACKUP_PASSPHRASE
  [ "$RESTORE_URI" != "${MONGODB_URI:-}" ] || die "RESTORE_URI is the live database; restore checks go to a throwaway server"
  [ -f "$in.docs" ] || die "$in.docs is missing, so there is nothing to check the restore against"
  expected="$(cat "$in.docs")"
  target="${MONGODB_DB_NAME}_restore_check"

  # --drop only ever reaches the renamed copy: every namespace goes to $target on the way in.
  if ! decrypt "$in" | mongorestore --uri="$RESTORE_URI" --archive --gzip --drop \
      --nsInclude="$MONGODB_DB_NAME.*" --nsFrom="$MONGODB_DB_NAME.*" --nsTo="$target.*" 2>"$LOG"; then
    show_errors "$LOG"
    die "the restore failed"
  fi

  restored="$(grep -oE '[0-9]+ document\(s\) restored successfully' "$LOG" | grep -oE '^[0-9]+' | tail -1 || true)"
  failed="$(grep -oE '[0-9]+ document\(s\) failed to restore' "$LOG" | grep -oE '^[0-9]+' | tail -1 || true)"
  if [ "${failed:-1}" != 0 ] || [ "${restored:-0}" != "$expected" ]; then
    die "restored ${restored:-0} of $expected documents (${failed:-unknown} failed)"
  fi
  echo "db_backup: every document came back"
}

cmd_mark() {
  need MONGODB_URI MONGODB_DB_NAME
  mask_host "$MONGODB_URI"
  [[ "$MONGODB_DB_NAME" =~ ^[A-Za-z0-9_-]+$ ]] || die "MONGODB_DB_NAME is not a plain name"
  if ! mongosh "$MONGODB_URI" --quiet --eval \
      "db.getSiblingDB('$MONGODB_DB_NAME').sandy_monitor.updateOne({_id: 'backup'}, {\$set: {kind: 'mark', at: new Date()}}, {upsert: true})" \
      >"$LOG" 2>&1; then
    show_errors "$LOG"
    die "the mark was not written"
  fi
  echo "db_backup: the night is marked as backed up"
}

case "${1:-}" in
  dump) [ $# -eq 2 ] || die "usage: $0 dump OUT"; cmd_dump "$2" ;;
  verify) [ $# -eq 2 ] || die "usage: $0 verify IN"; cmd_verify "$2" ;;
  mark) [ $# -eq 1 ] || die "usage: $0 mark"; cmd_mark ;;
  *) die "usage: $0 dump OUT | verify IN | mark" ;;
esac
