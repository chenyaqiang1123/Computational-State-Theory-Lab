"""Synthetic fixed-size cache experiment; costs are abstract units, not timings."""
import random, statistics, json

def run(trace, costs, capacity, policy):
    cache = {}
    total = hits = 0
    for t, key in enumerate(trace):
        if key in cache:
            hits += 1
            total += 1
            cache[key] = t
            continue
        total += costs[key]
        if len(cache) < capacity:
            cache[key] = t
        elif policy == 'lru':
            del cache[min(cache, key=cache.get)]
            cache[key] = t
        else:
            victim = min(cache, key=lambda k: (costs[k], cache[k]))
            if costs[key] >= costs[victim]:
                del cache[victim]
                cache[key] = t
    return {'cost': total, 'hits': hits}

def experiment():
    rows = []
    for mode in ('uniform','heterogeneous','phase_shift'):
        for seed in range(20):
            rng = random.Random(seed)
            costs = {k: 10 if mode == 'uniform' else (100 if k < 10 else 10) for k in range(100)}
            trace = [rng.randrange(100) if mode != 'phase_shift' or t < 2500 else rng.randrange(10,100) for t in range(5000)]
            a = run(trace,costs,10,'lru'); b = run(trace,costs,10,'cost')
            rows.append({'mode':mode,'seed':seed,'lru':a,'cost_policy':b,'saving':1-b['cost']/a['cost']})
    return rows

if __name__ == '__main__':
    rows=experiment()
    print(json.dumps({m: {'mean_saving':statistics.mean(r['saving'] for r in rows if r['mode']==m), 'min_saving':min(r['saving'] for r in rows if r['mode']==m)} for m in ('uniform','heterogeneous','phase_shift')},indent=2))
