"""The nightly database backup (`scripts/db_backup.sh`, `.github/workflows/db-backup.yml`).

The repository is public, so anything the backup workflow uploads can be downloaded by any
signed-in GitHub user. These tests pin what makes that safe and what makes the backup worth
having: the archive on disk is encrypted and nothing in plaintext is left beside it, an empty
or failed dump is a failure rather than a quiet file, and a backup only counts once every
document has come back out of it, on a throwaway server and under another name.

`mongodump` and `mongorestore` are stand-ins on PATH for most tests, so they run anywhere
gpg does. The last test runs the real tools (the `mongo:7.0` image) against the CI replica set.
"""
from __future__ import annotations

import os
import shutil
import subprocess  # nosec B404 - runs our own script and gpg, no shell
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "db_backup.sh"
WORKFLOW = ROOT / ".github" / "workflows" / "db-backup.yml"
PASSPHRASE = "correct horse battery staple"
PLAIN = b"PLAINTEXT-ARCHIVE-BYTES " * 64

pytestmark = pytest.mark.skipif(not shutil.which("gpg"), reason="gpg is not installed")


def _stub(bin_dir: Path, name: str, body: str) -> None:
    path = bin_dir / name
    path.write_text("#!/bin/sh\n" + body, encoding="utf-8")
    path.chmod(0o755)


@pytest.fixture
def tools(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (tmp_path / "PLAIN").write_bytes(PLAIN)
    return bin_dir


def _run(args, tmp_path, bin_dir, **env):
    full = {
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "HOME": str(tmp_path),
        "GNUPGHOME": str(tmp_path / "gnupg"),
    }
    (tmp_path / "gnupg").mkdir(exist_ok=True, mode=0o700)
    full.update(env)
    return subprocess.run(  # nosec B603
        ["bash", str(SCRIPT), *args], cwd=tmp_path, env=full, capture_output=True, text=True, timeout=60
    )


def _dumper(bin_dir: Path, tmp_path: Path, docs: str) -> None:
    _stub(bin_dir, "mongodump", f"""
echo "$@" > "{tmp_path}/dump-args"
cat "{tmp_path}/PLAIN"
printf '%s\\n' {docs} >&2
""")


DUMP_ENV = {"MONGODB_URI": "mongodb+srv://u:p@cluster0.example.net/", "MONGODB_DB_NAME": "sandy",
            "BACKUP_PASSPHRASE": PASSPHRASE}


def _decrypt(path: Path, tmp_path: Path, passphrase: str) -> subprocess.CompletedProcess:
    return subprocess.run(  # nosec B603 B607
        ["gpg", "--batch", "--quiet", "--pinentry-mode", "loopback", "--passphrase", passphrase,
         "--decrypt", str(path)],
        env={**os.environ, "GNUPGHOME": str(tmp_path / "gnupg")}, capture_output=True, timeout=60,
    )


def test_a_dump_without_its_settings_never_starts(tools, tmp_path):
    """No passphrase means nothing to encrypt with: the dump must not run at all, rather
    than run and leave a plaintext archive for the upload to pick up."""
    _dumper(tools, tmp_path, "'done dumping sandy.items (3 documents)'")
    env = {k: v for k, v in DUMP_ENV.items() if k != "BACKUP_PASSPHRASE"}
    done = _run(["dump", "out.gpg"], tmp_path, tools, **env)
    assert done.returncode != 0
    assert "BACKUP_PASSPHRASE" in done.stderr
    assert not (tmp_path / "dump-args").exists()
    assert not (tmp_path / "out.gpg").exists()


def test_the_archive_on_disk_is_encrypted_and_nothing_else_is_left(tools, tmp_path):
    _dumper(tools, tmp_path, "'done dumping sandy.items (3 documents)' 'done dumping sandy.users (1 document)'")
    (tmp_path / "gnupg").mkdir(mode=0o700)
    before = set(os.listdir(tmp_path))
    done = _run(["dump", "out.gpg"], tmp_path, tools, **DUMP_ENV)
    assert done.returncode == 0, done.stderr

    out = tmp_path / "out.gpg"
    assert PLAIN[:24] not in out.read_bytes()
    assert (tmp_path / "out.gpg.docs").read_text().strip() == "4"
    # Only the encrypted archive and its count: no dump folder, no plaintext temp file.
    assert set(os.listdir(tmp_path)) - before == {"out.gpg", "out.gpg.docs", "dump-args"}
    # The one database, gzipped, as a single archive stream.
    args = (tmp_path / "dump-args").read_text()
    assert "--db=sandy" in args and "--archive" in args and "--gzip" in args

    assert _decrypt(out, tmp_path, PASSPHRASE).stdout == PLAIN
    assert _decrypt(out, tmp_path, "another passphrase").returncode != 0
    # The URI is never echoed, so a log cannot leak it.
    assert "u:p@" not in done.stdout + done.stderr


def test_an_empty_dump_is_a_failure_not_a_backup(tools, tmp_path):
    """A wrong database name dumps nothing and mongodump still exits 0. A quiet empty file
    every night is worse than no backup: it looks like one."""
    _dumper(tools, tmp_path, "'writing nothing'")
    done = _run(["dump", "out.gpg"], tmp_path, tools, **DUMP_ENV)
    assert done.returncode != 0
    assert "no documents" in done.stderr
    assert not (tmp_path / "out.gpg").exists()


def test_a_failed_dump_leaves_no_archive(tools, tmp_path):
    _stub(tools, "mongodump", "echo 'Failed: connection refused' >&2\nexit 1\n")
    done = _run(["dump", "out.gpg"], tmp_path, tools, **DUMP_ENV)
    assert done.returncode != 0
    assert not (tmp_path / "out.gpg").exists()
    assert not (tmp_path / "out.gpg.docs").exists()


def _dump_ok(tools, tmp_path):
    _dumper(tools, tmp_path, "'done dumping sandy.items (3 documents)'")
    assert _run(["dump", "out.gpg"], tmp_path, tools, **DUMP_ENV).returncode == 0


def _restorer(bin_dir: Path, tmp_path: Path, restored: int, failed: int) -> None:
    _stub(bin_dir, "mongorestore", f"""
echo "$@" > "{tmp_path}/restore-args"
cat > "{tmp_path}/restored-bytes"
echo '{restored} document(s) restored successfully. {failed} document(s) failed to restore.' >&2
""")


VERIFY_ENV = {"RESTORE_URI": "mongodb://localhost:27018", "MONGODB_DB_NAME": "sandy",
              "BACKUP_PASSPHRASE": PASSPHRASE}


def test_a_backup_counts_only_when_every_document_comes_back(tools, tmp_path):
    _dump_ok(tools, tmp_path)

    _restorer(tools, tmp_path, restored=2, failed=1)
    short = _run(["verify", "out.gpg"], tmp_path, tools, **VERIFY_ENV)
    assert short.returncode != 0
    assert "2 of 3" in short.stderr

    _restorer(tools, tmp_path, restored=3, failed=0)
    whole = _run(["verify", "out.gpg"], tmp_path, tools, **VERIFY_ENV)
    assert whole.returncode == 0, whole.stderr
    # mongorestore was given the decrypted archive, not the encrypted file.
    assert (tmp_path / "restored-bytes").read_bytes() == PLAIN


def test_the_restore_check_writes_under_another_name_only(tools, tmp_path):
    """`--drop` is only safe because every collection is renamed into a database of its
    own on the way in: the live name is never a target, whatever server RESTORE_URI is."""
    _dump_ok(tools, tmp_path)
    _restorer(tools, tmp_path, restored=3, failed=0)
    assert _run(["verify", "out.gpg"], tmp_path, tools, **VERIFY_ENV).returncode == 0
    args = (tmp_path / "restore-args").read_text().split()
    assert "--nsInclude=sandy.*" in args
    assert "--nsFrom=sandy.*" in args
    assert "--nsTo=sandy_restore_check.*" in args
    assert "--uri=mongodb://localhost:27018" in args


def test_the_restore_check_refuses_the_live_server(tools, tmp_path):
    _dump_ok(tools, tmp_path)
    _restorer(tools, tmp_path, restored=3, failed=0)
    env = {**VERIFY_ENV, "RESTORE_URI": DUMP_ENV["MONGODB_URI"], "MONGODB_URI": DUMP_ENV["MONGODB_URI"]}
    done = _run(["verify", "out.gpg"], tmp_path, tools, **env)
    assert done.returncode != 0
    assert not (tmp_path / "restore-args").exists()


def test_the_workflow_runs_nightly_and_uploads_only_the_encrypted_archive():
    src = WORKFLOW.read_text(encoding="utf-8")
    assert "schedule:" in src and "cron:" in src and "workflow_dispatch:" in src
    for name in ("MONGODB_URI", "MONGODB_DB_NAME", "BACKUP_PASSPHRASE"):
        assert f"secrets.{name}" in src
    assert "scripts/db_backup.sh dump" in src and "scripts/db_backup.sh verify" in src
    # The last seven nights, and only the .gpg file (the .docs count stays on the runner).
    assert "retention-days: 7" in src
    uploads = [line.strip() for line in src.splitlines() if line.strip().startswith("path:")]
    assert uploads == ["path: ${{ env.ARCHIVE }}"]
    assert ".archive.gz.gpg" in src
    assert "contents: read" in src


REAL = os.getenv("SANDY_TEST_MONGO_URI", "")


def _image(name: str) -> bool:
    if not shutil.which("docker"):
        return False
    return subprocess.run(["docker", "image", "inspect", name], capture_output=True).returncode == 0  # nosec B603 B607


@pytest.mark.skipif(not REAL or not _image("mongo:7.0"),
                    reason="needs the CI replica set and the mongo:7.0 image")
def test_a_real_dump_restores_every_document(tmp_path):
    from pymongo import MongoClient

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for tool in ("mongodump", "mongorestore"):
        _stub(bin_dir, tool, f'exec docker run --rm -i --network host mongo:7.0 {tool} "$@"\n')

    client = MongoClient(REAL, serverSelectionTimeoutMS=5000)
    name = f"backup_test_{uuid.uuid4().hex[:8]}"
    try:
        client[name].items.insert_many([{"n": i} for i in range(5)])
        client[name].users.insert_one({"name": "a"})
        env = {"MONGODB_URI": REAL, "MONGODB_DB_NAME": name, "BACKUP_PASSPHRASE": PASSPHRASE}
        dump = _run(["dump", "out.gpg"], tmp_path, bin_dir, **env)
        assert dump.returncode == 0, dump.stderr
        assert (tmp_path / "out.gpg.docs").read_text().strip() == "6"

        env = {"RESTORE_URI": REAL, "MONGODB_DB_NAME": name, "BACKUP_PASSPHRASE": PASSPHRASE}
        check = _run(["verify", "out.gpg"], tmp_path, bin_dir, **env)
        assert check.returncode == 0, check.stderr
        copy = client[f"{name}_restore_check"]
        assert copy.items.count_documents({}) == 5 and copy.users.count_documents({}) == 1
    finally:
        client.drop_database(name)
        client.drop_database(f"{name}_restore_check")
        client.close()
