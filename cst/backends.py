"""Local file and SQLite artifact managers with version/generation-fenced leases."""
import hashlib, json, sqlite3, uuid
from pathlib import Path

class FileArtifactManager:
    def __init__(self,root,manager_id="file"):
        self.root=Path(root); self.root.mkdir(parents=True,exist_ok=True)
        self.manager_id=manager_id; self.manifest=self.root/"manifest.json"; self.leases={}
        self.records=json.loads(self.manifest.read_text()) if self.manifest.exists() else {}
    def _save(self): self.manifest.write_text(json.dumps(self.records,sort_keys=True))
    def register(self,state_id,tenant,version,payload,generation="1"):
        digest=hashlib.sha256(payload).hexdigest(); filename=digest+".blob"
        (self.root/filename).write_bytes(payload)
        self.records[state_id]={"tenant":tenant,"version":version,"generation":generation,"digest":digest,"filename":filename}
        self._save()
    def _record(self,ref,tenant):
        rec=self.records.get(ref.state_id)
        if not rec or rec["tenant"]!=tenant or rec["version"]!=ref.version or rec.get("generation","1")!=ref.generation:
            raise ValueError("file artifact identity/tenant/version/generation mismatch")
        data=(self.root/rec["filename"]).read_bytes()
        if hashlib.sha256(data).hexdigest()!=rec["digest"]: raise ValueError("file artifact digest mismatch")
        return rec
    def validate(self,ref,tenant): self._record(ref,tenant)
    def acquire(self,ref,plan_id):
        self._record(ref,self.records[ref.state_id]["tenant"])
        token=uuid.uuid4().hex; self.leases[token]=(ref.state_id,ref.version,ref.generation,plan_id); return token
    def restore(self,ref,lease):
        if self.leases.get(lease)!=(ref.state_id,ref.version,ref.generation,self.leases.get(lease,(None,None,None,None))[3]):
            raise PermissionError("invalid or stale file lease")
        rec=self._record(ref,self.records[ref.state_id]["tenant"])
        return (self.root/rec["filename"]).read_bytes()
    def release(self,lease): self.leases.pop(lease,None)

class SQLiteArtifactManager:
    def __init__(self,path,manager_id="sqlite"):
        self.path=str(path); self.manager_id=manager_id
        with sqlite3.connect(self.path) as db:
            db.execute("CREATE TABLE IF NOT EXISTS artifacts(state_id TEXT PRIMARY KEY, tenant TEXT, version TEXT, generation TEXT NOT NULL, payload BLOB, digest TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS leases(token TEXT PRIMARY KEY, state_id TEXT, version TEXT, generation TEXT, plan_id TEXT)")
    def register(self,state_id,tenant,version,payload,generation="1"):
        digest=hashlib.sha256(payload).hexdigest()
        with sqlite3.connect(self.path) as db:
            db.execute("INSERT OR REPLACE INTO artifacts VALUES(?,?,?,?,?,?)",(state_id,tenant,version,generation,payload,digest))
    def validate(self,ref,tenant):
        with sqlite3.connect(self.path) as db:
            row=db.execute("SELECT tenant,version,generation,payload,digest FROM artifacts WHERE state_id=?",(ref.state_id,)).fetchone()
        if not row or (row[0],row[1],row[2])!=(tenant,ref.version,ref.generation): raise ValueError("SQLite artifact identity/tenant/version/generation mismatch")
        if hashlib.sha256(row[3]).hexdigest()!=row[4]: raise ValueError("SQLite artifact digest mismatch")
    def acquire(self,ref,plan_id):
        with sqlite3.connect(self.path) as db:
            row=db.execute("SELECT version,generation FROM artifacts WHERE state_id=?",(ref.state_id,)).fetchone()
            if row!=(ref.version,ref.generation): raise ValueError("stale artifact generation at lease acquisition")
            token=uuid.uuid4().hex
            db.execute("INSERT INTO leases VALUES(?,?,?,?,?)",(token,ref.state_id,ref.version,ref.generation,plan_id))
        return token
    def restore(self,ref,lease):
        with sqlite3.connect(self.path) as db:
            row=db.execute("""SELECT a.payload,a.digest FROM artifacts a JOIN leases l
                ON a.state_id=l.state_id AND a.version=l.version AND a.generation=l.generation
                WHERE l.token=? AND a.state_id=? AND a.version=? AND a.generation=?""",
                (lease,ref.state_id,ref.version,ref.generation)).fetchone()
        if not row: raise PermissionError("invalid or stale SQLite lease")
        if hashlib.sha256(row[0]).hexdigest()!=row[1]: raise ValueError("SQLite artifact digest mismatch")
        return row[0]
    def release(self,lease):
        with sqlite3.connect(self.path) as db: db.execute("DELETE FROM leases WHERE token=?",(lease,))
