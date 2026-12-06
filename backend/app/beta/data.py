"""Account-owned portability. The operator-only purge uses the same scope inventory."""
import asyncio
import fcntl
import json
import os
import re
import shutil
import sqlite3
import tempfile
import zipfile
from contextlib import closing, contextmanager

import httpx
from starlette.background import BackgroundTask
from starlette.responses import StreamingResponse

from ..config import Settings
from ..core import APIError, TOKEN, compact_json, while_connected
from .gate import Beta, validate_beta
from .store import IDENTITY, MiB

CLOUD = {
    "zntx_records": "collection,id",
    "zntx_scientific_jobs": "id",
    "zntx_research_sessions": "id",
    "zntx_statistics_artifacts": "report_id,kind,id",
    "zntx_kg_versions": "id",
    "zntx_kg_entities": "version_id,id",
    "zntx_kg_names": "version_id,entity,namespace,normalized",
    "zntx_kg_edges": "version_id,id",
    "zntx_kg_evidence": "version_id,id",
    "zntx_kg_reviews": "version_id,edge,revision",
    "zntx_kg_snapshots": "version_id,id",
    "zntx_lab_members": "id",
    "zntx_lab_records": "project_id,id",
    "zntx_lab_revisions": "project_id,record_id,revision",
}
ARCHIVE_MAX = 160 * MiB
BUNDLE = re.compile(r"[a-f0-9]{64}\.json\Z")
LOCAL = (
    ("zntx.db", "workspace_records", "workspace_hash"),
    ("connector-vault.db", "credentials", "workspace_hash"),
    ("generated-images.db", "images", "workspace"),
    ("docking/jobs.sqlite", "jobs", "scope"),
    ("scientific/intelligence-vectors.sqlite", "vectors", "workspace"),
)
DOCKING_FILES = ("poses.pdbqt", "run.log", "scores.csv", "report.json", "receptor.pdbqt", "ligand.pdbqt", "config.txt")


@contextmanager
def volume_lock(root):
    root.mkdir(parents=True, exist_ok=True)
    with os.fdopen(os.open(root / "beta-active.lock", os.O_CREAT | os.O_RDWR, 0o600), "wb") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise RuntimeError("Stop the beta gateway before opening this volume for maintenance.") from error
        yield


def private_headers(beta):
    key = beta.auth.secret
    return {"apikey": key, **({"Authorization": "Bearer " + key} if not key.startswith("sb_secret_") else {})}


async def cloud_rows(beta, table, owner):
    url = beta.settings.supabase[0] + "/rest/v1/" + table
    columns = "id,label,role,created_at,revoked_at" if table == "zntx_lab_members" else "*"
    offset = 0
    while True:
        try:
            params = {"workspace_hash": "eq." + owner, "select": columns, "order": CLOUD[table], "limit": 12, "offset": offset}
            async with beta.services.stream("GET", url, params=params, headers=private_headers(beta), timeout=10) as response:
                if not response.is_success:
                    raise ValueError("Data unavailable")
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    if len(body) + len(chunk) > 32 * MiB:
                        raise APIError(413, "An account table exceeds the beta export limit. Use its individual exports.")
                    body.extend(chunk)
            rows = json.loads(body)
            if not isinstance(rows, list):
                raise ValueError("Missing row data")
        except (httpx.HTTPError, ValueError) as error:
            raise APIError(503, "The export could not read the private storage. Retry later.") from error
        if not rows:
            return
        yield rows
        offset += len(rows)


def local_rows(database, sql, args, *, writing=False):
    if not database.is_file():
        return []
    options = {} if writing else {"uri": True}
    path = database if writing else database.as_uri() + "?mode=ro"
    with closing(sqlite3.connect(path, **options)) as db, db:
        db.row_factory = sqlite3.Row
        if writing and sql.split()[2] not in {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}:
            return []
        return [dict(row) for row in db.execute(sql, args)]


async def build_archive(beta, account):
    scratch = tempfile.SpooledTemporaryFile(max_size=MiB, dir=beta.root)
    total = 0

    def add(amount):
        nonlocal total
        total += amount
        if total > ARCHIVE_MAX:
            raise APIError(413, "This account archive exceeds the beta export limit. Export individual reports or ask the coordinator.")

    def include(zipfile_, name, path):
        if path.is_file() and not path.is_symlink():
            add(path.stat().st_size)
            zipfile_.write(path, name)

    try:
        with zipfile.ZipFile(scratch, "w", zipfile.ZIP_DEFLATED, compresslevel=3) as archive:
            archive.writestr("account.json", compact_json({**account, "scope": "private beta",
                "excluded": ["provider credentials", "session credentials", "embedding caches", "device-local data"]}))
            scopes = await beta.store.scopes(account["id"])
            for item in scopes:
                owner, practice = item["owner"], item["practice"]
                if not TOKEN.fullmatch(owner) or practice and not IDENTITY.fullmatch(practice):
                    raise APIError(503, "The account has an invalid storage scope.")
                prefix = "practice/" + practice if practice else "workspace"
                for table in CLOUD:
                    async for rows in cloud_rows(beta, table, owner):
                        # Each JSON part is separately recoverable.
                        part = compact_json(rows)
                        add(len(part))
                        archive.writestr(prefix + "/" + table + "/" + str(len(archive.namelist())) + ".json", part)
                originals = beta.settings.scientific_directory / "originals" / owner
                for item_path in originals.glob("*.json"):
                    if BUNDLE.fullmatch(item_path.name):
                        include(archive, prefix + "/originals/" + item_path.name, item_path)
                include_local(beta, owner, prefix, archive, add, include)
        scratch.seek(0)
        return scratch
    except BaseException:
        scratch.close()
        raise


def include_local(beta, owner, prefix, archive, add, include):
    jobs = local_rows(beta.root / "docking/jobs.sqlite", "SELECT id,manifest FROM jobs WHERE scope=?", (owner,))
    for entry in jobs:
        if IDENTITY.fullmatch(entry["id"]):
            directory = beta.root / "docking/runs" / entry["id"]
            packed = entry["manifest"].encode()
            add(len(packed))
            archive.writestr(prefix + "/docking/" + entry["id"] + "/manifest.json", packed)
            for filename in DOCKING_FILES:
                include(archive, prefix + "/docking/" + entry["id"] + "/" + filename, directory / filename)
    images = beta.root / "generated-images.db"
    for entry in local_rows(images, "SELECT id,prompt,alt,mime,context,created_at FROM images WHERE workspace=?", (owner,)):
        if not re.fullmatch(r"[a-f0-9-]{32,64}", entry["id"]):
            continue
        folder = prefix + "/images/" + entry["id"] + "/"
        archive.writestr(folder + "metadata.json", compact_json(entry))
        matches = local_rows(images, "SELECT bytes FROM images WHERE workspace=? AND id=?", (owner, entry["id"]))
        if matches and (data := matches[0].get("bytes")):
            add(len(data))
            archive.writestr(folder + "original", data)


async def account_export(request, beta, account):
    if beta.archives.locked():
        raise APIError(429, "An account archive is already being prepared. Retry shortly.")
    if shutil.disk_usage(beta.root).free < beta.disk_floor + ARCHIVE_MAX:
        raise APIError(503, "The beta has insufficient storage to prepare an account archive.")
    await beta.archives.acquire()
    try:
        async with asyncio.timeout(120):
            archive = await while_connected(request, build_archive(beta, account))
    except BaseException as error:
        beta.archives.release()
        if isinstance(error, TimeoutError):
            raise APIError(504, "Preparing the account archive exceeded its time limit.") from error
        raise

    async def close_archive():
        if not archive.closed:
            archive.close()
            beta.archives.release()

    async def blocks():
        try:
            while data := archive.read(128 * 1024):
                yield data
        finally:
            await close_archive()
    return StreamingResponse(blocks(), media_type="application/zip",
                             headers={"Content-Disposition": 'attachment; filename="scrapetx-account.zip"'},
                             background=BackgroundTask(close_archive))


async def purge(beta, account):
    status = await beta.store.run(lambda db: db.execute("SELECT status,email FROM accounts WHERE id=?", (account,)).fetchone())
    if not status or status["status"] != "deletion_requested":
        raise APIError(409, "A verified account deletion request is required.")
    scopes = [entry["owner"] for entry in await beta.store.scopes(account)]
    if any(not TOKEN.fullmatch(owner) for owner in scopes):
        raise APIError(503, "The account has an invalid storage scope.")
    if scopes:
        response = await beta.services.post(beta.settings.supabase[0] + "/rest/v1/rpc/zntx_beta_purge_scopes",
            json={"p_workspaces": scopes}, headers=private_headers(beta), timeout=15, follow_redirects=False)
        if not response.is_success:
            raise APIError(503, "The scoped database purge failed. Check the beta database and retry maintenance.")
    for owner in scopes:
        originals = beta.settings.scientific_directory / "originals" / owner
        if originals.is_dir():
            await asyncio.to_thread(shutil.rmtree, originals)
        jobs = local_rows(beta.root / "docking/jobs.sqlite", "SELECT id FROM jobs WHERE scope=?", (owner,))
        for record in jobs:
            if IDENTITY.fullmatch(record["id"]):
                path = beta.root / "docking/runs" / record["id"]
                if path.is_dir():
                    await asyncio.to_thread(shutil.rmtree, path)
        for filename, table, col in LOCAL:
            await asyncio.to_thread(local_rows, beta.root / filename, f"DELETE FROM {table} WHERE {col}=?", (owner,), writing=True)
    await beta.auth.delete(account)

    def done(db):
        db.execute("DELETE FROM invitations WHERE email=?", (status["email"],))
        db.execute("DELETE FROM scopes WHERE account=?", (account,))
        db.execute("DELETE FROM counters WHERE subject=?", (account,))
        db.execute("DELETE FROM model_usage WHERE account=?", (account,))
        db.execute("DELETE FROM model_reservations WHERE account=?", (account,))
        db.execute("UPDATE accounts SET email=?,status='deleted' WHERE id=?", (account + "@deleted.invalid", account))
        beta.store.audit(db, "purged", "operator", account)
    await beta.store.run(done, write=True)


async def maintenance(command, target):
    settings = Settings.load()
    validate_beta(settings)
    if settings.values.get("SCRAPETX_BETA_ENABLED") != "1":
        raise ValueError("Connect to the dedicated private beta runtime.")
    async with httpx.AsyncClient(trust_env=False) as client:
        beta = Beta(settings, client)
        if command == "invite-operator":
            if target not in beta.store.admins:
                raise ValueError("The email must belong to a configured beta operator.")
            if not await beta.storage_ready():
                raise APIError(503, "Verify the dedicated beta database and Auth settings before sending an invitation.")
            await beta.auth.invite(target)
            return
        if command == "clear-sessions" and target is None:
            with volume_lock(beta.root):
                await beta.store.start()
                await beta.store.clear_sessions()
            return
        if command != "purge" or not IDENTITY.fullmatch(target or ""):
            raise ValueError("Use purge with a verified account ID, clear-sessions, or invite-operator with its configured email.")
        with volume_lock(beta.root):
            await beta.start()
            if not beta.safe_storage:
                raise APIError(503, "The dedicated beta storage could not be verified.")
            await purge(beta, target)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Private beta operator maintenance")
    parser.add_argument("command", choices=("purge", "invite-operator", "clear-sessions"))
    parser.add_argument("target", nargs="?")
    args = parser.parse_args()
    try:
        asyncio.run(maintenance(args.command, args.target))
        print("Beta maintenance operation completed.")
    except (APIError, RuntimeError, ValueError, httpx.HTTPError) as error:
        parser.exit(1, str(error) if not isinstance(error, httpx.HTTPError) else "Private storage unavailable.")
