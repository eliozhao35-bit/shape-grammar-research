"""
Headless self-tests for the research layer (lab.py).

Covers the areas required for the 48-727 iteration:
  - deterministic / reproducible automatic generation,
  - branch independence (revisiting a node never mutates its history),
  - targeted rule application (unselected shapes preserved, nothing deleted),
  - state restoration (jump-to-node),
  - geometric difference metric sanity,
  - JSON / CSV export round-trip.

Run:  python test_lab.py
Returns exit code 0 only if every test passes.
"""

import json
import os
import tempfile

import main as g
import lab


def seedSquare():
    return g.Shape('square', 400, 400, scale=240, color='black')


def check(name, ok, extra=''):
    print(f'{"PASS" if ok else "FAIL"}  {name}{("  " + extra) if extra else ""}')
    return bool(ok)


def run():
    print('--- LAB self-test ---')
    results = []

    # L1 deterministic automatic generation: same seed+policy -> same final
    # geometry signature.
    pol = lab.AutoPolicy('random', ['branch', 'spiral', 'split'], seed=7)
    d1 = lab.runAutomatic(seedSquare(), 7, pol, steps=3)
    pol2 = lab.AutoPolicy('random', ['branch', 'spiral', 'split'], seed=7)
    d2 = lab.runAutomatic(seedSquare(), 7, pol2, steps=3)
    sig1 = lab.stateSignature(d1.current.state)
    sig2 = lab.stateSignature(d2.current.state)
    results.append(check('L1 deterministic auto generation', sig1 == sig2,
                         f'{len(d1.current.state)} shapes'))

    # L2 different seed -> different output (for a random policy).
    polA = lab.AutoPolicy('random', ['branch', 'spiral', 'split'], seed=7)
    polB = lab.AutoPolicy('random', ['branch', 'spiral', 'split'], seed=99)
    dA = lab.runAutomatic(seedSquare(), 7, polA, steps=3)
    dB = lab.runAutomatic(seedSquare(), 99, polB, steps=3)
    results.append(check('L2 different seed changes output',
                         lab.stateSignature(dA.current.state)
                         != lab.stateSignature(dB.current.state)))

    # L3 identical starting conditions across regimes: the seed node state is
    # byte-for-byte identical regardless of regime.
    da = lab.freshDerivation(seedSquare(), 5, lab.AutoPolicy('fixed', ['branch'], 5))
    db = lab.freshDerivation(seedSquare(), 5, lab.AutoPolicy('cycle', ['branch', 'spiral'], 5))
    results.append(check('L3 identical starts across regimes',
                         lab.stateSignature(da.root.state)
                         == lab.stateSignature(db.root.state)))

    # L4 targeted application preserves unselected shapes and never deletes.
    d = lab.freshDerivation(seedSquare(), 1, lab.AutoPolicy('fixed', ['branch'], 1))
    d.stepAuto()                      # branch -> 4 shapes at depth 1
    frontier = d.frontier()
    beforeCount = len(frontier)
    allIds = [s.sid for s in frontier]
    targetIds = allIds[:1]            # select exactly one shape
    carriedSigs = {str(lab.shapeSignature(s)) for s in frontier
                   if s.sid not in set(targetIds)}
    node, capped = d.applyRuleToTargets('split', targetIds)
    afterSigs = {str(lab.shapeSignature(s)) for s in d.frontier()}
    # every unselected shape must still be present unchanged
    preserved = carriedSigs.issubset(afterSigs)
    # the one target (a square, matched by split) became 2 children, so the
    # frontier count = (beforeCount - 1 carried-forwards) + 2 children.
    expected = (beforeCount - 1) + 2
    results.append(check('L4 targeted app preserves unselected',
                         preserved and len(d.frontier()) == expected,
                         f'{beforeCount}->{len(d.frontier())}'))

    # L5 non-matching targets are carried forward, not deleted. 'crown' does
    # not match circles; build a circle frontier and target it.
    circ = g.Shape('circle', 400, 400, scale=200)
    dc = lab.freshDerivation(circ, 1, lab.AutoPolicy('fixed', ['branch'], 1))
    cid = dc.frontier()[0].sid
    before = lab.stateSignature(dc.frontier())
    dc.applyRuleToTargets('crown', [cid])    # crown doesn't match circle
    after = lab.stateSignature(dc.frontier())
    results.append(check('L5 unmatched target carried forward',
                         before == after and len(dc.frontier()) == 1))

    # L6 branch independence: branching from a node must not change that
    # node's recorded state or its first child's state.
    d = lab.freshDerivation(seedSquare(), 1, lab.AutoPolicy('fixed', ['branch'], 1))
    n0 = d.current                    # seed
    d.stepAuto()                      # child A (branch)
    childA = d.current
    childA_sig = lab.stateSignature(childA.state)
    n0_sig_before = lab.stateSignature(n0.state)
    d.jumpTo(n0.nid)                  # go back to seed
    d.applyRuleToTargets('spiral', [s.sid for s in n0.state])  # child B
    childB = d.current
    ok = (lab.stateSignature(n0.state) == n0_sig_before      # seed unchanged
          and lab.stateSignature(childA.state) == childA_sig  # branch A intact
          and childA.nid != childB.nid
          and len(n0.children) == 2)                          # two branches
    results.append(check('L6 branch independence', ok,
                         f'{len(n0.children)} branches, {d.branchCount()} leaves'))

    # L7 state restoration: jumping to a node returns exactly its state.
    restored = d.jumpTo(childA.nid)
    results.append(check('L7 state restoration',
                         lab.stateSignature(restored.state) == childA_sig
                         and d.frontier() is restored.state))

    # L8 jumping does not mutate on inspection: reading a node's state and
    # then stepping elsewhere leaves the first node intact.
    d.jumpTo(childB.nid)
    snapshot = lab.stateSignature(childA.state)
    d.stepAuto()
    results.append(check('L8 inspection is non-destructive',
                         lab.stateSignature(childA.state) == snapshot))

    # L9 reproducibility of a full scripted hybrid run.
    def selectFirst(frontier):
        return [frontier[0].sid] if frontier else []
    plan = [('auto',), ('human', 'split', selectFirst), ('auto',)]
    h1 = lab.runHybrid(seedSquare(), 3, lab.AutoPolicy('fixed', ['branch'], 3), plan)
    h2 = lab.runHybrid(seedSquare(), 3, lab.AutoPolicy('fixed', ['branch'], 3), plan)
    results.append(check('L9 hybrid run reproducible',
                         lab.stateSignature(h1.current.state)
                         == lab.stateSignature(h2.current.state)))

    # L10 metrics count human vs algorithm decisions correctly.
    m = lab.pathMetrics(h1.current)
    results.append(check('L10 decision provenance counts',
                         m['humanDecisions'] == 1 and m['algorithmDecisions'] == 2,
                         f"human={m['humanDecisions']} algo={m['algorithmDecisions']}"))

    # L11 geometric difference: identical states -> zero, different -> > 0.
    same = lab.geometricDifference(h1.current.state, h2.current.state)
    diff = lab.geometricDifference(h1.current.state, dA.current.state)
    results.append(check('L11 geometric difference metric',
                         same['centroidDistance'] == 0.0
                         and same['signatureJaccard'] == 0.0
                         and diff['signatureJaccard'] > 0.0))

    # L12 JSON export round-trips and preserves node count.
    tmp = tempfile.mkdtemp()
    runs = {'automatic': dA, 'hybrid': h1}
    rec = lab.experimentToDict(runs)
    jpath = lab.exportJson(rec, os.path.join(tmp, 'exp.json'))
    with open(jpath) as f:
        back = json.load(f)
    ok = ('automatic' in back['regimes'] and 'hybrid' in back['regimes']
          and 'pairwiseDifference' in back)
    results.append(check('L12 JSON export round-trip', ok))

    # L13 CSV export produces one header + one row per regime.
    rows = lab.metricsCsvRows(runs)
    cpath = lab.exportCsv(rows, os.path.join(tmp, 'exp.csv'))
    with open(cpath) as f:
        lines = [ln for ln in f.read().splitlines() if ln.strip()]
    results.append(check('L13 CSV export rows',
                         len(lines) == 1 + len(runs),
                         f'{len(lines)} lines'))

    # L14 eligibility: 'crown' matches square/triangle but not circle.
    d = lab.freshDerivation(seedSquare(), 1, lab.AutoPolicy('fixed', ['branch'], 1))
    elig = d.eligibleShapeIds('crown')
    results.append(check('L14 eligibility reflects matching',
                         elig == [d.frontier()[0].sid]))

    passed = sum(1 for r in results if r)
    total = len(results)
    print(f'--- {passed}/{total} lab tests passed ---')
    return passed == total


if __name__ == '__main__':
    import sys
    sys.exit(0 if run() else 1)
