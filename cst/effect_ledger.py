"""Separate SQLite ledger for external effects; never executes external operations."""
import sqlite3

_ALLOWED={
 "INTENT_RECORDED":{"DISPATCHED","REJECTED"},
 "DISPATCHED":{"OUTCOME_UNKNOWN","CONFIRMED","REJECTED"},
 "OUTCOME_UNKNOWN":{"CONFIRMED","REJECTED","COMPENSATION_PENDING"},
 "CONFIRMED":{"COMPENSATION_PENDING"},
 "COMPENSATION_PENDING":{"COMPENSATED"},
 "REJECTED":set(),"COMPENSATED":set()
}
_TERMINAL_NEEDS_RECEIPT={"CONFIRMED","REJECTED","COMPENSATED"}

class EffectLedger:
    def __init__(self,path):
        self.path=str(path)
        with sqlite3.connect(self.path) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS effects(
                operation_id TEXT PRIMARY KEY, tenant TEXT NOT NULL, target TEXT NOT NULL,
                operation TEXT NOT NULL, idempotency_key TEXT UNIQUE NOT NULL,
                status TEXT NOT NULL, receipt TEXT)""")

    def intent(self,operation_id,tenant,target,operation,idempotency_key):
        values=(operation_id,tenant,target,operation)
        if not all(isinstance(x,str) and x for x in values+(idempotency_key,)):
            raise ValueError("effect identity fields must be non-empty")
        with sqlite3.connect(self.path) as db:
            row=db.execute("SELECT operation_id,tenant,target,operation FROM effects WHERE idempotency_key=?",(idempotency_key,)).fetchone()
            if row:
                if row!=values: raise ValueError("idempotency key already bound to another operation")
                return operation_id
            db.execute("INSERT INTO effects VALUES(?,?,?,?,?,?,?)",(operation_id,tenant,target,operation,idempotency_key,"INTENT_RECORDED",None))
        return operation_id

    def transition(self,operation_id,new_status,receipt=None):
        if new_status in _TERMINAL_NEEDS_RECEIPT and (not isinstance(receipt,str) or not receipt):
            raise ValueError("terminal outcome requires an authoritative receipt reference")
        with sqlite3.connect(self.path) as db:
            row=db.execute("SELECT status FROM effects WHERE operation_id=?",(operation_id,)).fetchone()
            if not row: raise KeyError(operation_id)
            old=row[0]
            if new_status not in _ALLOWED[old]: raise ValueError(f"invalid transition {old}->{new_status}")
            db.execute("UPDATE effects SET status=?,receipt=COALESCE(?,receipt) WHERE operation_id=?",(new_status,receipt,operation_id))

    def reconcile(self,operation_id,authoritative_status,receipt_ref):
        if authoritative_status not in {"CONFIRMED","REJECTED"}:
            raise ValueError("reconciliation must provide an authoritative terminal outcome")
        current=self.get(operation_id)
        if current["status"]!="OUTCOME_UNKNOWN":
            raise ValueError("only unknown outcomes may be reconciled")
        self.transition(operation_id,authoritative_status,receipt=receipt_ref)

    def get(self,operation_id):
        with sqlite3.connect(self.path) as db:
            row=db.execute("SELECT operation_id,tenant,target,operation,idempotency_key,status,receipt FROM effects WHERE operation_id=?",(operation_id,)).fetchone()
        if row is None: raise KeyError(operation_id)
        return dict(zip(("operation_id","tenant","target","operation","idempotency_key","status","receipt"),row))
