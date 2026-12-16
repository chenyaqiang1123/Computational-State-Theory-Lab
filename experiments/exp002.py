"""Byte-capacity pilot; deterministic synthetic traces, abstract costs."""
import random, json, statistics, math

def run(trace, sizes, costs, capacity, policy):
    cache = {}; used=0; total=[0,0]; freq={}; last={}; clock=0.0
    for t,k in enumerate(trace):
        phase=int(t>=len(trace)//2)
        old=freq.get(k,0); gap=t-last.get(k,t)
        freq[k]=old*math.exp(-gap/250)+1 if policy in ('aged','value') else old+1
        last[k]=t
        if k in cache:
            total[phase]+=1
            if policy=='gds': cache[k]=clock+(costs[k]-1)/sizes[k]
            continue
        total[phase]+=costs[k]
        if sizes[k]>capacity: continue
        def score(v):
            if policy=='lru': return last[v]
            if policy=='lfu': return (freq[v],last[v])
            if policy=='aged': return (freq[v]*math.exp(-(t-last[v])/250),last[v])
            if policy=='gds': return cache[v]
            return (freq[v]*math.exp(-(t-last[v])/250)*(costs[v]-1)/sizes[v],last[v])
        while used+sizes[k]>capacity:
            v=min(cache,key=score)
            if policy=='gds': clock=cache[v]
            used-=sizes[v]; del cache[v]
        cache[k]=clock+(costs[k]-1)/sizes[k] if policy=='gds' else 0
        used+=sizes[k]
    return total

MODES = ('uniform', 'skew', 'shift', 'cheap_hot')


def workload(mode, seed):
    rng = random.Random(seed)
    sizes = [rng.randint(1, 8) for _ in range(100)]
    costs = [100 if i < 20 else 10 for i in range(100)]
    trace = []
    for t in range(5000):
        hot = range(20, 40) if mode == 'cheap_hot' or (mode == 'shift' and t >= 2500) else range(20)
        trace.append(rng.choice(hot) if mode != 'uniform' and rng.random() < .8 else rng.randrange(100))
    return trace, sizes, costs


def experiment():
    policies = ('lru', 'lfu', 'aged', 'gds', 'value')
    out = {}
    for mode in MODES:
        rows = []
        for seed in range(20):
            trace, sizes, costs = workload(mode, seed)
            results = {p: run(trace, sizes, costs, 50, p) for p in policies}
            rows.append({p:[1-sum(results[p])/sum(results['lru']),1-results[p][1]/results['lru'][1]] for p in policies})
        out[mode]={p:{'mean_saving':statistics.mean(x[p][0] for x in rows),'phase2_saving':statistics.mean(x[p][1] for x in rows),'min_saving':min(x[p][0] for x in rows)} for p in policies}
    return out

if __name__=='__main__': print(json.dumps(experiment(),indent=2))
