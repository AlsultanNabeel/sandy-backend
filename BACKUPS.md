# Database backups

The production database runs on Atlas M0, the free tier, which keeps no backups of its own.
`.github/workflows/db-backup.yml` takes one every night at 01:30 UTC, and whenever it is run by
hand (Actions > Database backup > Run workflow). It costs nothing: Actions minutes and artifact
storage are free for a public repository.

Each run:

1. Dumps the one database (`MONGODB_DB_NAME`) with `mongodump`, gzipped, piped straight into gpg
   (AES-256, symmetric, the passphrase in `BACKUP_PASSPHRASE`). The plaintext never touches the
   runner's disk. A dump with no documents in it fails the run.
2. Uploads the encrypted archive as a workflow artifact kept for 7 days, so the last seven nights
   are always there.
3. Restores that archive into a throwaway MongoDB on the runner, under `<db>_restore_check`, and
   fails unless every document came back.
4. Only then writes one row to the live database, `sandy_monitor` `_id: backup`, the time of the
   last good backup. The server alerts the owner when it is more than 26 hours old.

The logic is `scripts/db_backup.sh`; `tests/test_db_backup.py` pins it. A failed run emails the
repository owner, which is GitHub's default for scheduled workflows.

## Setup, once

In the repository: Settings > Secrets and variables > Actions > New repository secret.

| Secret | Value |
|---|---|
| `MONGODB_URI` | the Heroku config var of the same name: `heroku config:get MONGODB_URI -a sandy-robot` |
| `MONGODB_DB_NAME` | the Heroku config var of the same name |
| `BACKUP_PASSPHRASE` | a new random passphrase: `openssl rand -base64 32` |

Keep the passphrase in a password manager as well. GitHub never shows a secret again, and an
archive without its passphrase cannot be opened by anyone.

The dump holds what the server sealed as it sealed it: memories, moods, future messages, task
results, voiceprints and robot keys. The keys that open them live only in Heroku's config vars, so a
dump restored without them has every row and none of those words. Keep these three in the password
manager too, never in the repository and never beside the archive, and again after any change:

| Heroku config var | What cannot be read without it |
|---|---|
| `SANDY_LTM_KEY` | memories and everything else sealed at rest, and the robots' own keys |
| `SANDY_BIO_KEY` | voiceprints |
| `JWT_SECRET` | nothing stored; without it everyone signs in again |

Once a year, prove it: restore a night into a local `mongod` (below), start the server on it with the
three keys from the password manager, and open the memory screen. Words there mean the copy is good.

GitHub runners have no fixed address. If the cluster's Network Access list does not allow
`0.0.0.0/0`, the dump fails with a connection error.

## Restoring

On the Mac, once: `brew install gnupg` and
`brew tap mongodb/brew && brew install mongodb-database-tools`.

1. Download the night you want: Actions > Database backup > that run > Artifacts. It arrives as a
   zip holding one `.archive.gz.gpg` file; unzip it. From the terminal the same is
   `gh run download RUN_ID -n ARTIFACT_NAME`.
2. Decrypt it and restore it under a new database name. gpg asks for the passphrase.

   ```bash
   DB=the_value_of_MONGODB_DB_NAME
   gpg -d sandy-db-2026-12-21-0130.archive.gz.gpg \
     | mongorestore --uri "mongodb://localhost:27017" --archive --gzip \
         --nsInclude "$DB.*" --nsFrom "$DB.*" --nsTo "${DB}_restored.*"
   ```

   The URI here is a local `mongod`, to look at the data. For a recovery it is a new cluster's
   URI. Never restore over the live database: the rename keeps the copy apart from it.
3. To run production on the restored copy, point `MONGODB_URI` and `MONGODB_DB_NAME` on Heroku at
   it, then make the Atlas vector index with `python3 scripts/ensure_vector_index.py`. The index
   lives in Atlas, not in the dump (boot also makes it, in the background).

## Things to know

- Artifacts of a public repository can be downloaded by any signed-in GitHub user. That is why
  only the encrypted file is uploaded and why the passphrase has to be long and random.
- GitHub turns scheduled workflows off in a public repository after 60 days without a commit.
  Actions > Database backup > Enable workflow turns it back on. It sends no failure email then, so
  after a quiet month look at the date of the last run.
- A new passphrase applies from the next run. Archives made before it still need the old one,
  until they expire seven days later.
