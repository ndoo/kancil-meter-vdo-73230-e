"""Chains of a topology graph."""
from collections import defaultdict


def chains(N, E, term):
    adj = defaultdict(list)
    for i, j in E:
        adj[i].append(j); adj[j].append(i)
    stop = lambda i: len(adj[i]) != 2 or term[i]
    seen, out = set(), []
    for s in range(N):
        if not stop(s):
            continue
        for n in adj[s]:
            if (min(s, n), max(s, n)) in seen:
                continue
            ch, prev, cur = [s], s, n
            seen.add((min(s, n), max(s, n)))
            while True:
                ch.append(cur)
                if stop(cur):
                    break
                nx = adj[cur][0] if adj[cur][0] != prev else adj[cur][1]
                seen.add((min(cur, nx), max(cur, nx)))
                prev, cur = cur, nx
            out.append(ch)
    return out
