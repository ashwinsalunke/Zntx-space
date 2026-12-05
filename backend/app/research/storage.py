from datetime import datetime, timedelta, timezone

from ..science_storage import SUMMARY, ScientificJobs

RETENTION_DAYS = 30
TERMINAL = "('completed','cancelled','failed')"


def retention_cutoff(now=None):
    now = now or datetime.now(timezone.utc)
    return (now - timedelta(days=RETENTION_DAYS)).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class ResearchStore(ScientificJobs):
    def __init__(self, settings, client):
        super().__init__(settings, client, research=True)

    async def sessions(self, owner, project, actor):
        scope = [""]
        if actor:
            scope.append(actor)
        if self.rest:
            scope_filter = "in.(\"\",\"" + actor + "\")" if actor else "eq."
            return await self.rest.query(self.table, params={
                "workspace_hash": "eq." + owner, "project_id": "eq." + project, "scope_actor": scope_filter,
                "updated_at": "gte." + retention_cutoff(), "select": SUMMARY + ",scope_actor",
                "order": "updated_at.desc,id", "limit": 30,
            })
        args = ",".join("?" for _ in scope)
        return await self.sql(f"select {SUMMARY},scope_actor from {self.table} where workspace_hash=? and project_id=? "
                              f"and scope_actor in ({args}) and updated_at>=? order by updated_at desc,id limit 30",
                              (owner, project, *scope, retention_cutoff()))

    async def remove(self, row):
        owner, project, identity, revision = (row[key] for key in ("workspace_hash", "project_id", "id", "revision"))
        if self.rest:
            rows = await self.rest.query(self.table, "DELETE", {
                "workspace_hash": "eq." + owner, "project_id": "eq." + project, "id": "eq." + identity,
                "revision": "eq." + str(revision), "status": "in.(completed,cancelled,failed)", "select": "id",
            })
        else:
            rows = await self.sql(f"delete from {self.table} where workspace_hash=? and project_id=? and id=? "
                                  f"and revision=? and status in {TERMINAL} returning id", (owner, project, identity, revision))
        return bool(rows)

    async def expired(self):
        cutoff = retention_cutoff()
        if self.rest:
            rows = await self.rest.query(self.table, params={
                "status": "in.(completed,cancelled,failed)", "updated_at": "lt." + cutoff,
                "select": "workspace_hash,project_id,id,revision", "order": "updated_at", "limit": 100,
            })
            for row in rows:
                await self.remove(row)
        else:
            await self.sql(f"delete from {self.table} where status in {TERMINAL} and updated_at<? returning id", (cutoff,))
