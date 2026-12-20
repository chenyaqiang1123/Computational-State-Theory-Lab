"""Toy adapters proving that the CST envelope need not standardize payload bytes."""
from dataclasses import dataclass
import hashlib

@dataclass(frozen=True)
class Artifact:
    state_id: str
    recovery_class: str
    payload: bytes | None
    digest: str | None
    recipe: str | None = None
    version: str = "1"

class ByteArtifactAdapter:
    def capture(self,state_id,payload):
        return Artifact(state_id,"RESTORABLE",bytes(payload),hashlib.sha256(payload).hexdigest())
    def restore(self,artifact):
        if artifact.payload is None: raise ValueError("payload absent")
        if hashlib.sha256(artifact.payload).hexdigest()!=artifact.digest: raise ValueError("digest mismatch")
        return artifact.payload

class RecipeAdapter:
    def __init__(self,recipes): self.recipes=recipes
    def capture(self,state_id,recipe,version="1"):
        if recipe not in self.recipes: raise KeyError(recipe)
        return Artifact(state_id,"RECOMPUTABLE",None,None,recipe,version)
    def restore(self,artifact):
        fn=self.recipes.get(artifact.recipe)
        if fn is None: raise ValueError("recipe unavailable")
        result=fn()
        if not isinstance(result,bytes): raise TypeError("recipe must return bytes")
        return result

class ApproximateAdapter:
    def capture(self,state_id,payload,validator):
        transformed=bytes((x//16)*16 for x in payload)
        return {"state_id":state_id,"payload":transformed,"validator":validator,"source_digest":hashlib.sha256(payload).hexdigest()}
    def restore(self,artifact,original,quality_budget):
        result=artifact["payload"]
        if len(result)!=len(original): raise ValueError("shape mismatch")
        error=sum(abs(a-b) for a,b in zip(result,original))
        if error>quality_budget: raise ValueError("quality budget exceeded")
        return result

class ProtectedRecordAdapter:
    def __init__(self): self.records={}
    def put(self,state_id,payload): self.records[state_id]=bytes(payload)
    def evict(self,state_id): raise PermissionError("protected record cannot be evicted by generic artifact policy")
    def read(self,state_id): return self.records[state_id]
