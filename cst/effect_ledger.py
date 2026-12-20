"""Separate SQLite ledger for external effects; does not execute external operations."""
import sqlite3
from pathlib import Path

_ALLOWED={
 "INTENT_RECORDED":{"DISPATCHED","REJECTED"},
 "DISPATCHED":{"OUTCOME_UNKNOWN","CONFIRMED","REJECTED"},
 "OUTCOME_UNKNOWN":{"CONFIRMED","REJECTED","COMPENSATION_PENDING"},
 "CONFIRMED":{"COMPENSATION_PENDING"},
 "COMPENSATION_PENDING":{"COMPENSATED"},
 "REJECTED":set(),"COMPENSATED":set()
}
class EffectLedger:
    def __init__(self,path):
        self.path=str(path)
        with sqlite3.connect(self.path) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS effects(
                operation_id TEXT PRIMARY KEY, tenant TEXT NOT NULL, target TEXT NOT NULL,
                operation TEXT NOT NULL, idempotency_key TEXT UNIQUE NOT NULL,
                status TEXT NOT NULL, receipt TEXT)""")
    def intent(self,operation_id,tenant,target,operation,idempotency_key):
        with sqlite3.connect(self.path) as db:
            row=db.execute("SELECT operation_id,tenant,target,operation FROM effects WHERE idempotency_key=?",(idempotency_key,)).fetchone()
            if row:
                if row!=(operation_id,tenant,target,operation): raise ValueError("idempotency key already bound to another operation")
                return operation_id
            db.execute("INSERT INTO effects VALUES(?,?,?,?,?,?,?)",(operation_id,tenant,target,operation,idempotency_key,"INTENT_RECORDED",None))
        return operation_id
    def transition(self,operation_id,new_status,receipt=None):
        with sqlite3.connect(self.path) as db:
            row=db.execute("SELECT status FROM effects WHERE operation_id=?",(operation_id,)).fetchone()
            if not row: raise KeyError(operation_id)
            old=row[0]
            if new_status not in _ALLOWED[old]: raise ValueError(f"invalid transition {old}->{new_status}")
            db.execute("UPDATE effects SET status=?,receipt=COALESCE(?,receipt) WHERE operation_id=?",(new_status,receipt,operation_id))
    def get(self,operation_id):
        with sqlite3.connect(self.path) as db:
            row=db.execute("SELECT operation_id,tenant,target,operation,idempotency_key,status,receipt FROM effects WHERE operation_id=?",(operation_id,)).fetchone()
        if row is None: raise KeyError(operation_id)
        return dict(zip(("operation_id","tenant","target","operation","idempotency_key","status","receipt"),row))
