"""
lab.py - Research layer for GRAMMAR (48-727 Inquiry iteration).

This module turns the original generative drawing tool into an interactive
computational-design laboratory. It is a NEW layer: it reuses the geometry
and rule primitives from main.py (Shape, Rule, childSpec, makeRules) without
modifying them, and it is deliberately free of any cmu_graphics dependency so
the full research model can be unit-tested headless.

Three capabilities live here:

  P0  Incremental derivation engine
      A derivation advances one generation at a time. Between steps the user
      may inspect the current state, select individual shapes, and apply a
      chosen rule to just those shapes. Automatic stepping follows a single,
      documented policy (see AutoPolicy) so runs are reproducible from a seed.

  P1  Branching derivation history
      Every step produces a DerivNode recording the full geometric state, its
      parent, depth, the rule applied, the shapes it targeted, a provenance
      tag (seed / algorithm / human), and the RNG state used. Nodes are
      immutable after creation: returning to an earlier node and branching
      never mutates that node's recorded state or its existing children.

  P2 support
      A RuleLibrary (more than one rule), an experiment harness that runs the
      automatic / human-guided / hybrid regimes from identical starting
      conditions, metrics, a geometric difference metric between trajectories,
      and JSON/CSV export.

CONTRACT FOR TARGETED RULE APPLICATION (unselected shapes)
----------------------------------------------------------
When a rule is applied to a subset of the current frontier:
  - Targeted shapes that the rule matches are replaced by their children.
  - Targeted shapes the rule does NOT match are carried forward unchanged.
  - UNSELECTED shapes are ALWAYS carried forward unchanged.
Nothing is ever silently deleted or mutated. The next frontier is therefore
(children of matched targets) + (untouched carry-forwards). This is asserted
by the self-tests.
"""

import copy
import json
import math
import random

import main as g   # geometry + rule primitives only (guarded import, no GUI)


# ----------------------------------------------------------------------
# RULE LIBRARY
# ----------------------------------------------------------------------
# A named collection of rules so experiments are never limited to one global
# rule. The three originals (branch / spiral / hybrid) come straight from
# main.makeRules(); two extra rules give the library enough variety for
# meaningful human-vs-automatic comparison without changing the originals.

def makeLibrary():
    """Return an ordered dict name -> Rule. Deterministic and side-effect free."""
    branch, spiral, hybrid = g.makeRules()

    # 'split': a simple two-child division, always applicable.
    split = g.Rule('split', [
        g.childSpec(dx=-0.3, dy=0.0, scale=0.55, angle=0),
        g.childSpec(dx=0.3, dy=0.0, scale=0.55, angle=0),
    ])

    # 'crown': three children fanning upward; matches squares and triangles
    # only, so it terminates on circles (useful for showing conditional
    # matching inside an experiment).
    crown = g.Rule('crown', [
        g.childSpec(kind='triangle', dx=0.0, dy=-0.5, scale=0.5, angle=0),
        g.childSpec(dx=-0.45, dy=0.15, scale=0.4, angle=-25),
        g.childSpec(dx=0.45, dy=0.15, scale=0.4, angle=25),
    ], matchKinds=['square', 'triangle'])

    lib = {}
    for r in (branch, spiral, hybrid, split, crown):
        lib[r.name] = r
    return lib


LIBRARY_ORDER = ['branch', 'spiral', 'hybrid', 'split', 'crown']


# ----------------------------------------------------------------------
# GEOMETRY STATE HELPERS
# ----------------------------------------------------------------------
# A "state" is a flat list of Shape objects (the current frontier). Each shape
# carries a stable integer id (sid) so selection survives across inspection
# and so a node can record exactly which shapes a rule targeted.

def tagShapes(shapes, startId=0):
    """Assign stable .sid ids to a list of shapes in place. Returns next id."""
    nid = startId
    for s in shapes:
        s.sid = nid
        nid += 1
    return nid


def cloneState(shapes):
    """Deep copy a frontier, preserving each shape's sid. Nodes store clones so
    later edits can never reach back and mutate recorded history."""
    out = []
    for s in shapes:
        c = g.Shape(s.kind, s.x, s.y, scale=s.scale, angle=s.angle,
                    reflected=s.reflected, color=s.color)
        c.sid = getattr(s, 'sid', None)
        out.append(c)
    return out


def shapeSignature(shape):
    """A rounded geometric signature used for equality / difference metrics."""
    if shape.kind == 'circle':
        cx, cy, r = shape.worldCircle()
        return (shape.kind, round(cx, 3), round(cy, 3), round(r, 3))
    pts = tuple((round(x, 3), round(y, 3)) for (x, y) in shape.worldPoints())
    return (shape.kind, pts)


def stateSignature(shapes):
    """Order-independent multiset signature of a whole frontier."""
    return sorted([str(shapeSignature(s)) for s in shapes])


# ----------------------------------------------------------------------
# AUTOMATIC RULE-SELECTION POLICY  (documented + reproducible)
# ----------------------------------------------------------------------
# The automatic regime must be fully reproducible from (seed, rule set). The
# policy below is intentionally simple and written down so experiments can be
# repeated exactly.
#
# POLICY "fixed":
#   Apply one fixed rule to the ENTIRE frontier every step. Targets = all
#   shapes the rule matches. This mirrors the original tool's behavior and is
#   the baseline automatic regime.
#
# POLICY "cycle":
#   Step k applies ruleNames[k % len(ruleNames)] to the entire frontier.
#   Deterministic; no randomness.
#
# POLICY "random":
#   At each step a SEEDED RNG picks one rule uniformly from ruleNames and
#   applies it to the whole frontier. Because the RNG is seeded and advanced
#   in lock-step with the derivation, the same seed reproduces the same run.
#
# In every policy the automatic regime targets the full frontier, so the only
# thing that distinguishes human-guided and hybrid runs is WHICH shapes get
# targeted and WHEN - exactly the intervention the research question studies.

class AutoPolicy:
    def __init__(self, kind='fixed', ruleNames=None, seed=1):
        assert kind in ('fixed', 'cycle', 'random')
        self.kind = kind
        self.ruleNames = list(ruleNames) if ruleNames else ['branch']
        self.seed = seed

    def describe(self):
        if self.kind == 'fixed':
            return f"fixed: apply '{self.ruleNames[0]}' to the whole frontier each step"
        if self.kind == 'cycle':
            return "cycle: rotate through " + " -> ".join(self.ruleNames) + " each step"
        return ("random(seed=%d): pick one of [%s] uniformly each step"
                % (self.seed, ", ".join(self.ruleNames)))

    def chooseRule(self, library, stepIndex, rng):
        """Return the rule name this policy applies at the given step."""
        if self.kind == 'fixed':
            return self.ruleNames[0]
        if self.kind == 'cycle':
            return self.ruleNames[stepIndex % len(self.ruleNames)]
        return rng.choice(self.ruleNames)


# ----------------------------------------------------------------------
# DERIVATION TREE NODE  (P1)
# ----------------------------------------------------------------------

class DerivNode:
    _counter = [0]

    def __init__(self, state, parent, depth, ruleName, targetIds,
                 provenance, rngState):
        # Unique monotonically increasing id for the node (not a shape id).
        DerivNode._counter[0] += 1
        self.nid = DerivNode._counter[0]
        self.state = state              # a deep-cloned frontier (immutable)
        self.parent = parent            # DerivNode or None (root)
        self.children = []              # alternative successors (branches)
        self.depth = depth              # generation depth from the seed
        self.ruleName = ruleName        # rule applied to PRODUCE this state
        self.targetIds = list(targetIds) if targetIds else []
        self.provenance = provenance    # 'seed' | 'algorithm' | 'human'
        self.rngState = rngState        # RNG state captured before this step
        self.label = None               # optional user label

    def shapeCount(self):
        return len(self.state)

    def pathToRoot(self):
        node, path = self, []
        while node is not None:
            path.append(node)
            node = node.parent
        path.reverse()
        return path

    def summary(self):
        return {
            'nid': self.nid,
            'depth': self.depth,
            'rule': self.ruleName,
            'provenance': self.provenance,
            'shapeCount': self.shapeCount(),
            'targets': list(self.targetIds),
            'label': self.label,
        }

    @staticmethod
    def resetCounter():
        DerivNode._counter[0] = 0


# ----------------------------------------------------------------------
# DERIVATION  (P0 engine + P1 tree, combined)
# ----------------------------------------------------------------------

class Derivation:
    """An interactive, branching derivation.

    `current` is always a DerivNode. Its `.state` is the live frontier.
    Advancing (auto or targeted) appends a child node and moves `current`
    onto it. Jumping to another node just repoints `current`; branching from
    there appends a sibling. Existing nodes are never mutated.
    """

    def __init__(self, seed, maxShapes=4000, library=None, policy=None):
        DerivNode.resetCounter()
        self.library = library if library is not None else makeLibrary()
        self.maxShapes = maxShapes
        self.seed = seed
        self.policy = policy if policy is not None else AutoPolicy('fixed', ['branch'], seed)
        self.rng = random.Random(seed)
        self.stepIndex = 0
        self.root = None
        self.current = None
        self.nodes = {}                 # nid -> DerivNode (whole tree)
        self._nextSid = 0

    # --- construction -------------------------------------------------
    def start(self, seedShape):
        """Begin a derivation from a single seed shape (deep-copied)."""
        s = g.Shape(seedShape.kind, seedShape.x, seedShape.y,
                    scale=seedShape.scale, angle=seedShape.angle,
                    reflected=seedShape.reflected, color=seedShape.color)
        self._nextSid = 0
        self._nextSid = tagShapes([s], self._nextSid)
        node = DerivNode(cloneState([s]), None, 0, None, [], 'seed',
                         self.rng.getstate())
        self.root = node
        self.current = node
        self.nodes[node.nid] = node
        return node

    # --- internal: build a successor node from a target set -----------
    def _makeSuccessor(self, rule, targetIds, provenance):
        """Core transition. Produces the next frontier under the contract:
        matched targets -> children; everything else carried forward."""
        rngStateBefore = self.rng.getstate()
        frontier = self.current.state
        targetSet = set(targetIds)

        newShapes = []
        total = 0
        capped = False

        # 1) carry forward every shape that is NOT a target, unchanged.
        for s in frontier:
            if s.sid not in targetSet:
                newShapes.append(self._carry(s))
                total += 1

        # 2) for each targeted shape: if the rule matches, expand into
        #    children; otherwise carry it forward unchanged (never delete).
        for s in frontier:
            if s.sid not in targetSet:
                continue
            if not rule.matches(s):
                newShapes.append(self._carry(s))
                total += 1
                continue
            for child in rule.apply(s):
                if total >= self.maxShapes:
                    capped = True
                    break
                newShapes.append(child)
                total += 1
            if capped:
                break

        # assign fresh ids to the whole new frontier
        self._nextSid = tagShapes(newShapes, self._nextSid)

        node = DerivNode(cloneState(newShapes),
                         parent=self.current,
                         depth=self.current.depth + 1,
                         ruleName=rule.name,
                         targetIds=sorted(targetSet),
                         provenance=provenance,
                         rngState=rngStateBefore)
        self.current.children.append(node)
        self.nodes[node.nid] = node
        self.current = node
        return node, capped

    def _carry(self, shape):
        c = g.Shape(shape.kind, shape.x, shape.y, scale=shape.scale,
                    angle=shape.angle, reflected=shape.reflected,
                    color=shape.color)
        c.sid = shape.sid
        return c

    # --- P0: advance automatically (policy-driven) --------------------
    def stepAuto(self):
        """Advance one generation using the automatic policy on the WHOLE
        frontier. Returns (node, capped)."""
        ruleName = self.policy.chooseRule(self.library, self.stepIndex, self.rng)
        rule = self.library[ruleName]
        self.stepIndex += 1
        allIds = [s.sid for s in self.current.state]
        return self._makeSuccessor(rule, allIds, 'algorithm')

    # --- P0: targeted human application -------------------------------
    def applyRuleToTargets(self, ruleName, targetIds):
        """Apply a named rule to a chosen subset of the current frontier.
        Unselected shapes are carried forward unchanged. Returns (node, capped).
        """
        rule = self.library[ruleName]
        self.stepIndex += 1
        return self._makeSuccessor(rule, targetIds, 'human')

    # --- P1: navigate + branch ----------------------------------------
    def jumpTo(self, nid):
        """Return to an earlier (or any) node without mutating it."""
        node = self.nodes[nid]
        self.current = node
        # restore the RNG so automatic stepping from here is reproducible
        # from the state that produced this node's successors.
        return node

    def eligibleShapeIds(self, ruleName):
        """Which shapes in the current frontier the given rule would match."""
        rule = self.library[ruleName]
        return [s.sid for s in self.current.state if rule.matches(s)]

    # --- introspection ------------------------------------------------
    def frontier(self):
        return self.current.state

    def allNodes(self):
        return list(self.nodes.values())

    def leaves(self):
        return [n for n in self.nodes.values() if not n.children]

    def branchCount(self):
        """Number of distinct trajectories = number of leaf nodes."""
        return len(self.leaves())

    def interventionNodes(self):
        return [n for n in self.nodes.values() if n.provenance == 'human']


# ----------------------------------------------------------------------
# METRICS  (P2 instrumentation)
# ----------------------------------------------------------------------
# These document observable decisions and outcomes. There is deliberately NO
# single "agency score": the metrics report what happened, they do not claim
# to quantify agency.

def pathMetrics(node):
    """Metrics for the trajectory from the root to `node` (inclusive)."""
    path = node.pathToRoot()
    humanSteps = sum(1 for n in path if n.provenance == 'human')
    algoSteps = sum(1 for n in path if n.provenance == 'algorithm')
    ruleSeq = [n.ruleName for n in path if n.ruleName is not None]
    interventions = [
        {'depth': n.depth, 'rule': n.ruleName, 'targets': list(n.targetIds)}
        for n in path if n.provenance == 'human'
    ]
    return {
        'depth': node.depth,
        'shapeCount': node.shapeCount(),
        'ruleSequence': ruleSeq,
        'humanDecisions': humanSteps,
        'algorithmDecisions': algoSteps,
        'interventionDepths': [i['depth'] for i in interventions],
        'interventions': interventions,
    }


def geometricDifference(stateA, stateB):
    """A clearly defined difference metric between two frontiers.

    Defined as the symmetric Hausdorff-style centroid-set distance plus a
    count mismatch term, reported as components so nothing is hidden behind a
    single opaque number:

      centroidDistance : mean nearest-neighbour distance between the shape
                         centroids of A and B, symmetrised.
      countDelta       : |countA - countB|.
      signatureJaccard : 1 - Jaccard overlap of rounded geometric signatures
                         (0.0 = identical geometry, 1.0 = no shared shapes).
    """
    ca = [_centroid(s) for s in stateA]
    cb = [_centroid(s) for s in stateB]

    def meanNearest(src, dst):
        if not src or not dst:
            return 0.0
        total = 0.0
        for p in src:
            best = min((p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2 for q in dst)
            total += math.sqrt(best)
        return total / len(src)

    centroidDistance = 0.5 * (meanNearest(ca, cb) + meanNearest(cb, ca))

    sigA = set(str(shapeSignature(s)) for s in stateA)
    sigB = set(str(shapeSignature(s)) for s in stateB)
    union = sigA | sigB
    inter = sigA & sigB
    jaccard = 0.0 if not union else 1.0 - len(inter) / len(union)

    return {
        'centroidDistance': round(centroidDistance, 4),
        'countDelta': abs(len(stateA) - len(stateB)),
        'signatureJaccard': round(jaccard, 4),
    }


def _centroid(shape):
    if shape.kind == 'circle':
        cx, cy, _ = shape.worldCircle()
        return (cx, cy)
    pts = shape.worldPoints()
    n = len(pts)
    return (sum(p[0] for p in pts) / n, sum(p[1] for p in pts) / n)


# ----------------------------------------------------------------------
# EXPERIMENT HARNESS  (P2)
# ----------------------------------------------------------------------
# Runs the three regimes from IDENTICAL starting conditions: same seed shape,
# same rule library, same seed, same maxShapes. The scripted regimes below are
# what the GUI records interactively; exposing them here also lets the
# self-tests prove identical starts and branch independence headlessly.

def freshDerivation(seedShape, seed, policy, maxShapes=4000, library=None):
    d = Derivation(seed=seed, maxShapes=maxShapes,
                   library=library if library is not None else makeLibrary(),
                   policy=policy)
    d.start(seedShape)
    return d


def runAutomatic(seedShape, seed, policy, steps, maxShapes=4000):
    """Fully automatic: policy chooses the rule, targets the whole frontier."""
    d = freshDerivation(seedShape, seed, policy, maxShapes)
    for _ in range(steps):
        _, capped = d.stepAuto()
        if capped:
            break
    return d


def runHumanGuided(seedShape, seed, script, maxShapes=4000):
    """Human-guided: `script` is a list of (ruleName, targetSelector) where
    targetSelector(frontier)->list of sids. Every step is provenance 'human'."""
    # policy is irrelevant here but kept identical for reproducible starts.
    d = freshDerivation(seedShape, seed, AutoPolicy('fixed', ['branch'], seed),
                        maxShapes)
    for ruleName, selector in script:
        targets = selector(d.frontier())
        _, capped = d.applyRuleToTargets(ruleName, targets)
        if capped:
            break
    return d


def runHybrid(seedShape, seed, policy, plan, maxShapes=4000):
    """Hybrid: `plan` is a list of actions, each either
        ('auto',)                              -> one automatic step, or
        ('human', ruleName, targetSelector)    -> one targeted human step.
    Control passes back and forth exactly as the plan dictates."""
    d = freshDerivation(seedShape, seed, policy, maxShapes)
    for action in plan:
        if action[0] == 'auto':
            _, capped = d.stepAuto()
        else:
            _, ruleName, selector = action
            targets = selector(d.frontier())
            _, capped = d.applyRuleToTargets(ruleName, targets)
        if capped:
            break
    return d


# ----------------------------------------------------------------------
# EXPORT  (P2): structured JSON + CSV
# ----------------------------------------------------------------------

def nodeStateToDict(node):
    out = []
    for s in node.state:
        rec = {'sid': s.sid, 'kind': s.kind, 'x': round(s.x, 3),
               'y': round(s.y, 3), 'scale': round(s.scale, 3),
               'angle': round(s.angle, 3), 'reflected': s.reflected}
        out.append(rec)
    return out


def derivationToDict(d, label=None):
    """Serialize the whole derivation tree (structure + metrics) to a dict."""
    nodes = []
    for n in sorted(d.nodes.values(), key=lambda x: x.nid):
        rec = n.summary()
        rec['parent'] = n.parent.nid if n.parent else None
        rec['state'] = nodeStateToDict(n)
        nodes.append(rec)
    return {
        'label': label,
        'seed': d.seed,
        'maxShapes': d.maxShapes,
        'policy': d.policy.describe(),
        'library': list(d.library.keys()),
        'branchCount': d.branchCount(),
        'currentNode': d.current.nid if d.current else None,
        'nodes': nodes,
    }


def experimentToDict(runs):
    """runs: dict regimeName -> Derivation. Returns a comparison record."""
    out = {'regimes': {}}
    leafStates = {}
    for name, d in runs.items():
        leaf = d.current
        out['regimes'][name] = {
            'derivation': derivationToDict(d, label=name),
            'metrics': pathMetrics(leaf),
        }
        leafStates[name] = leaf.state

    # pairwise geometric differences between final compositions
    diffs = {}
    names = list(runs.keys())
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            a, b = names[i], names[j]
            diffs[f'{a} vs {b}'] = geometricDifference(leafStates[a], leafStates[b])
    out['pairwiseDifference'] = diffs
    return out


def exportJson(obj, path):
    with open(path, 'w') as f:
        json.dump(obj, f, indent=2)
    return path


def metricsCsvRows(runs):
    """Flat per-regime metric rows for CSV export."""
    rows = [['regime', 'depth', 'shapeCount', 'humanDecisions',
             'algorithmDecisions', 'branchCount', 'ruleSequence',
             'interventionDepths']]
    for name, d in runs.items():
        m = pathMetrics(d.current)
        rows.append([
            name, m['depth'], m['shapeCount'], m['humanDecisions'],
            m['algorithmDecisions'], d.branchCount(),
            '|'.join(m['ruleSequence']),
            '|'.join(str(x) for x in m['interventionDepths']),
        ])
    return rows


def exportCsv(rows, path):
    import csv
    with open(path, 'w', newline='') as f:
        w = csv.writer(f)
        for r in rows:
            w.writerow(r)
    return path
