"""Two independent local artifact managers used to test federation across data planes."""
import hashlib, json, sqlite3, uuid
from pathlib import Path

class FileArtifactManager:
    def __init__(self,root,manager_id="file"):
        self.root=Path(root); self.root.mkdir(parents=True,exist_ok=True)
        self.manager_id=manager_id; self.manifest=self.root/"manifest.json"; self.leases={}
        if self.manifest.exists(): self.records=json.loads(self.manifest.read_text())
        else: self.records={}
    def _save(self): self.manifest.write_text(json.dumps(self.records,sort_keys=True))
    def register(self,state_id,tenant,version,payload):
        digest=hashlib.sha256(payload).hexdigest(); filename=digest+".blob"
        (self.root/filename).write_bytes(payload)
        self.records[state_id]={"tenant":tenant,"version":version,"digest":digest,"filename":filename}
        self._save()
    def validate(self,ref,tenant):
        rec=self.records.get(ref.state_id)
        if not rec or rec["tenant"]!=tenant or rec["version"]!=ref.version: raise ValueError("file artifact identity/tenant/version mismatch")
        data=(self.root/rec["filename"]).read_bytes()
        if hashlib.sha256(data).hexdigest()!=rec["digest"]: raise ValueError("file artifact digest mismatch")
    def acquire(self,ref,plan_id):
        token=uuid.uuid4().hex; self.leases[token]=(ref.state_id,plan_id); return token
    def restore(self,ref,lease):
        if self.leases.get(lease,(None,None))[0]!=ref.state_id: raise PermissionError("invalid file lease")
        rec=self.records[ref.state_id]; data=(self.root/rec["filename"]).read_bytes()
        if hashlib.sha256(data).hexdigest()!=rec["digest"]: raise ValueError("file artifact digest mismatch")
        return data
    def release(self,lease): self.leases.pop(lease,None)

class SQLiteArtifactManager:
    def __init__(self,path,manager_id="sqlite"):
        self.path=str(path); self.manager_id=manager_id
        with sqlite3.connect(self.path) as db:
            db.execute("CREATE TABLE IF NOT EXISTS artifacts(state_id TEXT PRIMARY KEY, tenant TEXT, version TEXT, payload BLOB, digest TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS leases(token TEXT PRIMARY KEY, state_id TEXT, plan_id TEXT)")
    def register(self,state_id,tenant,version,payload):
        digest=hashlib.sha256(payload).hexdigest()
        with sqlite3.connect(self.path) as db:
            db.execute("INSERT OR REPLACE INTO artifacts VALUES(?,?,?,?,?)",(state_id,tenant,version,payload,digest))
    def validate(self,ref,tenant):
        with sqlite3.connect(self.path) as db:
            row=db.execute("SELECT tenant,version,payload,digest FROM artifacts WHERE state_id=?",(ref.state_id,)).fetchone()
        if not row or row[0]!=tenant or row[1]!=ref.version: raise ValueError("SQLite artifact identity/tenant/version mismatch")
        if hashlib.sha256(row[2]).hexdigest()!=row[3]: raise ValueError("SQLite artifact digest mismatch")
    def acquire(self,ref,plan_id):
        token=uuid.uuid4().hex
        with sqlite3.connect(self.path) as db: db.execute("INSERT INTO leases VALUES(?,?,?)",(token,ref.state_id,plan_id))
        return token
    def restore(self,ref,lease):
        with sqlite3.connect(self.path) as db:
            active=db.execute("SELECT 1 FROM leases WHERE token=? AND state_id=?",(lease,ref.state_id)).fetchone()
            row=db.execute("SELECT payload,digest FROM artifacts WHERE state_id=?",(ref.state_id,)).fetchone()
        if not active: raise PermissionError("invalid SQLite lease")
        if not row or hashlib.sha256(row[0]).hexdigest()!=row[1]: raise ValueError("SQLite artifact digest mismatch")
        return row[0]
    def release(self,lease):
        with sqlite3.connect(self.path) as db: db.execute("DELETE FROM leases WHERE token=?",(lease,))
