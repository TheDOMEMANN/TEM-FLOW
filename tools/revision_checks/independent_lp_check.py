"""Independent linear-programming check of TEM-FLOW prospective widths.

Usage:  python tools/revision_checks/independent_lp_check.py SRC_DIR [TREES] [--output FILE]

SRC_DIR is the folder containing temflow/ (the repository's src). The structural
kernel temflow/_structural_tree.py is loaded from there and its prospective
width profiles W(l, b) are compared with a direct linear program on random
trees, for every destination l and every missing-record budget b <= r.

The LP does not call the kernel. It builds each record's row from the tree
independently and, following the paired-allocation formulation (Supplementary
S1.1), computes for every removal set D of size min(b, m):

    maximise x_l - x'_l
    subject to x, x' >= 0, sum(x) = sum(x') = M,
               |H_i (x - x')| <= 2 eta_i for every surviving record i,

and takes the maximum over D. Two deliberately mutated kernels (error not
doubled; one budget split skipped) must each be detected.

Random inputs: integer total, integer errors, fixed seed. This is a
computational check by the author's own code, not an external review of
the proof.
"""
from itertools import combinations
from pathlib import Path
import argparse, importlib.util, json, random, sys, types

import numpy as np
from scipy.optimize import linprog

SEED = 2026121301
MAX_BUDGET = 2


def load_kernel(src_dir, mutate=None):
    path = Path(src_dir) / "temflow" / "_structural_tree.py"
    text = path.read_text(encoding="utf-8")
    if mutate:
        old, new = mutate
        assert text.count(old) == 1, "mutation anchor not found"
        text = text.replace(old, new)
    module = types.ModuleType("kernel_under_test" if not mutate else "mutated_kernel")
    module.__dict__["__file__"] = str(path)
    sys.modules[module.__name__] = module
    exec(compile(text, str(path), "exec"), module.__dict__)
    return module, path


MUTATIONS = {
    "error_not_doubled": ("min(M,2*a[k].error)", "min(M,a[k].error)"),
    "budget_split_skipped": ("max(a[j]+b[k-j] for j in range(k+1))", "max(a[j]+b[k-j] for j in range(max(1,k)))"),
}


def random_tree(rng):
    n = rng.randint(4, 9)
    edges = [(rng.randrange(v), v) for v in range(1, n)]
    degree = [0] * n
    for u, v in edges:
        degree[u] += 1; degree[v] += 1
    leaves = [v for v in range(n) if degree[v] == 1]
    k = rng.randint(2, len(leaves)) if len(leaves) >= 2 else len(leaves)
    terminals = sorted(rng.sample(leaves, k))
    records = []
    for e in range(len(edges)):
        for _ in range(rng.choice([0, 0, 1, 1, 1, 2])):
            records.append({"id": f"r{len(records)}", "edge": e, "error": float(rng.randint(0, 3))})
    while len(records) > 7:
        records.pop(rng.randrange(len(records)))
    for i, r in enumerate(records):
        r["id"] = f"r{i}"
    return {"nodes": [f"v{i}" for i in range(n)], "edges": edges, "terminals": terminals,
            "records": records, "mass": float(rng.randint(5, 12))}


def side_rows(tree):
    """Row of destinations on the far side of each edge, from node 0."""
    n = len(tree["nodes"]); adj = [[] for _ in range(n)]
    for e, (u, v) in enumerate(tree["edges"]):
        adj[u].append((v, e)); adj[v].append((u, e))
    rows = []
    for e, (u, v) in enumerate(tree["edges"]):
        # component reached from v without crossing e
        seen, stack = {v}, [v]
        while stack:
            a = stack.pop()
            for b, f in adj[a]:
                if f != e and b not in seen:
                    seen.add(b); stack.append(b)
        if 0 in seen:  # orient away from node 0
            seen = set(range(n)) - seen
        rows.append(np.array([1.0 if t in seen else 0.0 for t in tree["terminals"]]))
    return rows


def lp_width(tree, rows, target_index, budget):
    L = len(tree["terminals"]); M = tree["mass"]; recs = tree["records"]
    if L == 1:
        return 0.0
    best = 0.0
    for removed in combinations(range(len(recs)), min(budget, len(recs))):
        A_ub, b_ub = [], []
        for i, r in enumerate(recs):
            if i in removed:
                continue
            h = rows[r["edge"]]
            A_ub.append(np.r_[h, -h]); b_ub.append(2 * r["error"])
            A_ub.append(np.r_[-h, h]); b_ub.append(2 * r["error"])
        c = np.zeros(2 * L); c[target_index] = -1.0; c[L + target_index] = 1.0
        A_eq = np.vstack([np.r_[np.ones(L), np.zeros(L)], np.r_[np.zeros(L), np.ones(L)]])
        res = linprog(c, A_ub=np.array(A_ub) if A_ub else None, b_ub=np.array(b_ub) if b_ub else None,
                      A_eq=A_eq, b_eq=[M, M], bounds=(0, None), method="highs")
        assert res.success
        best = max(best, -res.fun)
    return best


def kernel_widths(module, tree, r):
    ledger = module.from_payload(tree)
    w = ledger.profiles(r)["widths"]
    return [w[t] for t in tree["terminals"]]


def run(src_dir, trees, output=None):
    kernel, path = load_kernel(src_dir)
    mutants = {name: load_kernel(src_dir, m)[0] for name, m in MUTATIONS.items()}
    rng = random.Random(SEED)
    cases = 0; max_diff = 0.0; lp_solves = 0
    detected = {name: 0 for name in MUTATIONS}
    for _ in range(trees):
        tree = random_tree(rng)
        rows = side_rows(tree)
        kw = kernel_widths(kernel, tree, MAX_BUDGET)
        mw = {name: kernel_widths(m, tree, MAX_BUDGET) for name, m in mutants.items()}
        for li in range(len(tree["terminals"])):
            for b in range(MAX_BUDGET + 1):
                ref = lp_width(tree, rows, li, b)
                lp_solves += 1
                cases += 1
                max_diff = max(max_diff, abs(ref - kw[li][b]))
                for name in MUTATIONS:
                    detected[name] += abs(ref - mw[name][li][b]) > 1e-9
    result = {"kernel": str(path.as_posix()), "seed": SEED, "trees": trees, "max_budget": MAX_BUDGET,
              "terminal_budget_cases": cases, "max_abs_difference": max_diff,
              "mutated_kernel_disagreements": detected,
              "pass": max_diff <= 1e-9 and all(v > 0 for v in detected.values())}
    print(f"{trees} trees, {cases} terminal-budget cases: max |kernel - LP| = {max_diff:.3g}; "
          f"mutants detected in {detected} cases; {'PASS' if result['pass'] else 'FAIL'}", flush=True)
    if output:
        Path(output).parent.mkdir(parents=True, exist_ok=True)
        Path(output).write_text(json.dumps({k: v for k, v in result.items() if k != "kernel"}, indent=2) + "\n",
                                encoding="utf-8")
    return result


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("src", type=Path)
    ap.add_argument("trees", type=int, nargs="?", default=300)
    ap.add_argument("--output", type=Path)
    a = ap.parse_args()
    raise SystemExit(0 if run(a.src, a.trees, a.output)["pass"] else 1)
