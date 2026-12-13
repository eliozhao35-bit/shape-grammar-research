"""
lab_ui.py - GUI integration for the research layer.

This wires the pure research engine in lab.py into the existing GRAMMAR
cmu_graphics app as a NEW "Lab" tab and a research canvas mode. It touches the
original code only through a handful of small hooks in main.py (register the
tab, build its widgets, and delegate canvas/mouse/draw when the Lab tab is
active). Everything specific to the laboratory lives here.

The Lab has two canvas modes:
  EXPLORE  - one large canvas showing the current derivation frontier with
             selection + eligibility highlighting, and a derivation-tree strip
             down the right side of the canvas.
  COMPARE  - up to three derivations side by side (automatic / human-guided /
             hybrid), each with its own mini derivation tree, metrics, and the
             pairwise geometric difference between final compositions.

Visual language:
  - algorithm-directed transitions / nodes : neutral ink + gray
  - human-directed transitions / nodes     : the accent red
  - selected shapes   : accent red, thicker stroke
  - eligible shapes   : dashed-feel lighter accent outline (ring)
"""

import os
import time

from cmu_graphics import (drawRect, drawLine, drawCircle, drawPolygon,
                          drawLabel, rgb)

import lab


REGIMES = ['automatic', 'human-guided', 'hybrid']


# ----------------------------------------------------------------------
# STATE
# ----------------------------------------------------------------------

class LabState:
    """All research-workspace state, hung off app.lab."""

    def __init__(self, app):
        # geometry/seed shared with the main tool's seed kind so experiments
        # start from a recognisable primitive.
        self.seed = 1
        self.maxShapes = 2000
        self.library = lab.makeLibrary()
        self.regime = 'hybrid'
        self.ruleName = lab.LIBRARY_ORDER[0]
        self.policyKind = 'fixed'
        self.policyRules = ['branch']
        self.mode = 'EXPLORE'              # EXPLORE | COMPARE
        self.selection = set()            # selected sids on the current node
        self.message = ''
        self.messageTimer = 0
        # saved runs for COMPARE, keyed by regime name
        self.runs = {}
        self.derivation = None
        self.resetDerivation(app)

    # --- policy helpers ------------------------------------------------
    def makePolicy(self):
        return lab.AutoPolicy(self.policyKind, list(self.policyRules), self.seed)

    def seedShape(self, app):
        # Reuse the main tool's seed kind, re-centered in the (larger) lab
        # canvas. A fixed scale keeps experiments comparable.
        import main as g
        cx = app.canvasW / 2
        cy = app.height / 2
        return g.Shape(app.shape.kind, cx, cy, scale=220, color=app.ink)

    def resetDerivation(self, app):
        self.derivation = lab.freshDerivation(
            self.seedShape(app), self.seed, self.makePolicy(), self.maxShapes,
            self.library)
        self.selection = set()
        self.notify(app, 'new derivation from seed')

    def notify(self, app, text):
        self.message = text
        self.messageTimer = app.stepsPerSecond * 4


def ensureLab(app):
    # app.lab is created eagerly in main.onAppStart (outside redrawAll),
    # because cmu_graphics forbids assigning app.* during a redraw. If it is
    # somehow missing while drawing, return a transient instance WITHOUT
    # assigning it to app, so we never trip the redraw guard.
    existing = getattr(app, 'lab', None)
    if existing is not None:
        return existing
    inRedraw = getattr(getattr(app, '_app', None), 'inRedrawAll', False)
    if inRedraw:
        return LabState(app)          # transient; do not write app.lab
    app.lab = LabState(app)
    return app.lab


# ----------------------------------------------------------------------
# ACTIONS
# ----------------------------------------------------------------------

def actStepAuto(app):
    L = ensureLab(app)
    _, capped = L.derivation.stepAuto()
    L.selection = set()
    L.notify(app, 'auto step (algorithm)' + ('  [CAP]' if capped else ''))


def actApplyToSelection(app):
    L = ensureLab(app)
    if not L.selection:
        L.notify(app, 'select shapes first, then apply')
        return
    _, capped = L.derivation.applyRuleToTargets(L.ruleName, list(L.selection))
    L.notify(app, f"applied '{L.ruleName}' to {len(L.selection)} shape(s) (human)"
             + ('  [CAP]' if capped else ''))
    L.selection = set()


def actApplyToAll(app):
    """Human application to the whole frontier (still provenance 'human')."""
    L = ensureLab(app)
    ids = [s.sid for s in L.derivation.frontier()]
    _, capped = L.derivation.applyRuleToTargets(L.ruleName, ids)
    L.selection = set()
    L.notify(app, f"applied '{L.ruleName}' to all (human)"
             + ('  [CAP]' if capped else ''))


def actCycleRule(app):
    L = ensureLab(app)
    i = lab.LIBRARY_ORDER.index(L.ruleName)
    L.ruleName = lab.LIBRARY_ORDER[(i + 1) % len(lab.LIBRARY_ORDER)]


def actSelectEligible(app):
    L = ensureLab(app)
    L.selection = set(L.derivation.eligibleShapeIds(L.ruleName))
    L.notify(app, f'selected {len(L.selection)} eligible for {L.ruleName}')


def actClearSelection(app):
    ensureLab(app).selection = set()


def actBranchHere(app):
    """Mark intent to branch: next apply creates a sibling off current node.
    In this model every apply already appends a child, so branching is simply
    jumping back to the parent and applying a different rule. This helper jumps
    to the parent so the user's next action forks a new trajectory."""
    L = ensureLab(app)
    node = L.derivation.current
    if node.parent is not None:
        L.derivation.jumpTo(node.parent.nid)
        L.selection = set()
        L.notify(app, f'at node {node.parent.nid}: next apply creates a new branch')
    else:
        L.notify(app, 'already at the root (seed)')


def actJumpParent(app):
    L = ensureLab(app)
    node = L.derivation.current
    if node.parent is not None:
        L.derivation.jumpTo(node.parent.nid)
        L.selection = set()
        L.notify(app, f'jumped to node {node.parent.nid} (depth {L.derivation.current.depth})')


def actReset(app):
    ensureLab(app).resetDerivation(app)


def actCycleSeedKind(app):
    import main as g
    i = g.KINDS.index(app.shape.kind)
    app.shape.kind = g.KINDS[(i + 1) % len(g.KINDS)]
    ensureLab(app).resetDerivation(app)


def actCyclePolicy(app):
    L = ensureLab(app)
    order = ['fixed', 'cycle', 'random']
    i = order.index(L.policyKind)
    L.policyKind = order[(i + 1) % len(order)]
    # fixed uses one rule; cycle/random use a small default rule set
    if L.policyKind == 'fixed':
        L.policyRules = [L.ruleName]
    else:
        L.policyRules = ['branch', 'spiral', 'split']
    L.notify(app, 'policy: ' + L.makePolicy().describe())


def actToggleMode(app):
    L = ensureLab(app)
    L.mode = 'COMPARE' if L.mode == 'EXPLORE' else 'EXPLORE'


# --- COMPARE: capture the current derivation into a regime slot --------

def actCaptureRegime(app):
    L = ensureLab(app)
    L.runs[L.regime] = L.derivation
    L.notify(app, f"captured current derivation as '{L.regime}'")


def actCycleRegime(app):
    L = ensureLab(app)
    i = REGIMES.index(L.regime)
    L.regime = REGIMES[(i + 1) % len(REGIMES)]


def actRunExperimentSuite(app):
    """Run all three regimes from identical starts with a built-in scripted
    protocol so COMPARE always has something to show, then switch to COMPARE.
    The human-guided and hybrid scripts are deterministic and documented."""
    L = ensureLab(app)
    seed = L.seed
    shape = L.seedShape(app)

    # identical computational constraints across all three
    pol = lab.AutoPolicy('cycle', ['branch', 'spiral', 'split'], seed)

    # automatic: 3 policy-driven steps
    autoRun = lab.runAutomatic(shape, seed, pol, steps=3, maxShapes=L.maxShapes)

    # human-guided: pick a rule + a target subset each step (first half of
    # the frontier), fully specified so it reproduces exactly.
    def firstHalf(frontier):
        ids = [s.sid for s in frontier]
        return ids[:max(1, len(ids) // 2)]

    def firstOne(frontier):
        return [frontier[0].sid] if frontier else []

    guidedScript = [
        ('branch', firstOne),
        ('split', firstHalf),
        ('crown', firstHalf),
    ]
    guidedRun = lab.runHumanGuided(shape, seed, guidedScript, maxShapes=L.maxShapes)

    # hybrid: auto, then one human redirect, then auto again
    hybridPlan = [
        ('auto',),
        ('human', 'split', firstHalf),
        ('auto',),
    ]
    hybridRun = lab.runHybrid(shape, seed, pol, hybridPlan, maxShapes=L.maxShapes)

    L.runs = {
        'automatic': autoRun,
        'human-guided': guidedRun,
        'hybrid': hybridRun,
    }
    L.mode = 'COMPARE'
    L.notify(app, 'ran all three regimes (identical seed/rules/constraints)')


def actExport(app):
    """Export the current comparison (or just the current derivation) to
    JSON + CSV under exports/, and an SVG of each final composition."""
    import main as g
    L = ensureLab(app)
    try:
        folder = 'exports'
        os.makedirs(folder, exist_ok=True)
        stamp = time.strftime('%Y%m%d-%H%M%S')

        runs = L.runs if L.runs else {L.regime: L.derivation}
        rec = lab.experimentToDict(runs)
        jpath = os.path.join(folder, f'experiment-{stamp}.json')
        lab.exportJson(rec, jpath)

        rows = lab.metricsCsvRows(runs)
        cpath = os.path.join(folder, f'experiment-{stamp}.csv')
        lab.exportCsv(rows, cpath)

        # one SVG per regime final composition
        for name, d in runs.items():
            svg = g.buildSvg(d.current.state, int(app.canvasW), int(app.height))
            spath = os.path.join(folder, f'composition-{name}-{stamp}.svg')
            with open(spath, 'w') as f:
                f.write(svg)

        L.notify(app, f'exported JSON+CSV+SVG to {folder}/ ({len(runs)} regime(s))')
    except Exception as e:
        L.notify(app, 'export failed: ' + str(e))


# ----------------------------------------------------------------------
# WIDGET CONSTRUCTION  (built into app.widgetsByTab['Lab'])
# ----------------------------------------------------------------------

# Vertical layout constants, kept in one place so headings (drawn in the
# View) and controls (built here) never collide. Each section = a heading
# row (HROW) followed by control rows spaced CROW apart. Button labels are
# kept short so they never clip inside a half-width button at the minimum
# panel width (pw ~= 260 -> half ~= 126px -> ~16 monospace chars at size 12).
LAB_Y = {
    'mode_h': 92,   'mode': 104,
    'seed_h': 146,  'seed_btn': 158,  'seed_slider': 198,
    'ctrl_h': 240,  'ctrl1': 252,     'ctrl2': 282,
    'sel_h': 322,   'sel1': 334,      'sel2': 364,
    'exp_h': 404,   'exp1': 416,      'exp2': 446,      'exp3': 476,
    'info': 520,    # status block below the controls
}


def _clip(text, n=16):
    return text if len(text) <= n else text[:n - 1] + '\u2026'


def buildLabTab(app, Button, Slider):
    px = app.px
    pw = app.pw
    half = (pw - 8) / 2
    Y = LAB_Y
    buttons = []
    sliders = []

    ensureLab(app)

    # WORKSPACE MODE
    buttons.append(Button(px, Y['mode'], half, 26, 'mode',
                          actToggleMode,
                          getLabel=lambda a: _clip(ensureLab(a).mode.lower())))
    buttons.append(Button(px + half + 8, Y['mode'], half, 26, 'reset',
                          actReset))

    # SEED & AUTOMATIC POLICY
    buttons.append(Button(px, Y['seed_btn'], half, 24, 'seed kind',
                          actCycleSeedKind,
                          getLabel=lambda a: _clip('seed=' + a.shape.kind)))
    buttons.append(Button(px + half + 8, Y['seed_btn'], half, 24, 'policy',
                          actCyclePolicy,
                          getLabel=lambda a: _clip('pol=' + ensureLab(a).policyKind)))
    sliders.append(Slider(px, Y['seed_slider'], pw, 'seed', 1, 999,
                          lambda a: ensureLab(a).seed,
                          _setSeed, integer=True))

    # DERIVATION CONTROL
    buttons.append(Button(px, Y['ctrl1'], half, 26, 'step auto', actStepAuto))
    buttons.append(Button(px + half + 8, Y['ctrl1'], half, 26, 'to parent',
                          actJumpParent))
    buttons.append(Button(px, Y['ctrl2'], half, 24, 'branch', actBranchHere))
    buttons.append(Button(px + half + 8, Y['ctrl2'], half, 24, 'rule',
                          actCycleRule,
                          getLabel=lambda a: _clip(ensureLab(a).ruleName)))

    # SELECTION & INTERVENTION
    buttons.append(Button(px, Y['sel1'], half, 24, 'sel eligible',
                          actSelectEligible))
    buttons.append(Button(px + half + 8, Y['sel1'], half, 24, 'clear sel',
                          actClearSelection))
    buttons.append(Button(px, Y['sel2'], half, 26, 'apply sel',
                          actApplyToSelection))
    buttons.append(Button(px + half + 8, Y['sel2'], half, 26, 'apply all',
                          actApplyToAll))

    # EXPERIMENT (3 regimes)
    buttons.append(Button(px, Y['exp1'], half, 24, 'regime', actCycleRegime,
                          getLabel=lambda a: _clip(ensureLab(a).regime)))
    buttons.append(Button(px + half + 8, Y['exp1'], half, 24, 'capture',
                          actCaptureRegime))
    buttons.append(Button(px, Y['exp2'], pw, 28, 'run 3 regimes',
                          actRunExperimentSuite))
    buttons.append(Button(px, Y['exp3'], pw, 26, 'export JSON/CSV/SVG',
                          actExport))

    app.widgetsByTab['Lab'] = (buttons, sliders)


def _setSeed(app, v):
    L = ensureLab(app)
    L.seed = int(v)
    L.resetDerivation(app)


# ----------------------------------------------------------------------
# PANEL HEADINGS (text drawn by main.drawPanel when the Lab tab is active)
# ----------------------------------------------------------------------

def _wrap(text, width):
    """Greedy word-wrap into lines of at most `width` characters."""
    words = text.split()
    lines, cur = [], ''
    for w in words:
        if not cur:
            cur = w
        elif len(cur) + 1 + len(w) <= width:
            cur += ' ' + w
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def drawLabHeadings(app, sectionLabel):
    px = app.px
    pw = app.pw
    L = ensureLab(app)
    Y = LAB_Y
    sectionLabel(app, 'WORKSPACE MODE', Y['mode_h'])
    sectionLabel(app, 'SEED & AUTOMATIC POLICY', Y['seed_h'])
    sectionLabel(app, 'DERIVATION CONTROL', Y['ctrl_h'])
    sectionLabel(app, 'SELECTION & INTERVENTION', Y['sel_h'])
    sectionLabel(app, 'EXPERIMENT (3 REGIMES)', Y['exp_h'])

    d = L.derivation
    node = d.current
    # character budget for the status column, at size-11 monospace (~6.5px/ch)
    cols = max(24, int(pw / 6.6))

    y = Y['info']
    sectionLabel(app, 'STATE', y)
    y += 18
    drawLabel(f'node {node.nid}  depth {node.depth}  '
              f'shapes {node.shapeCount()}  sel {len(L.selection)}',
              px, y, size=11, align='left', fill=app.ink, font='monospace')
    y += 17
    prov = node.provenance
    provColor = app.accent if prov == 'human' else app.grayText
    drawLabel(_clip(f'last: {prov}  rule={node.ruleName}', cols),
              px, y, size=11, align='left', fill=provColor, font='monospace')
    y += 17
    drawLabel(_clip(f'branches {d.branchCount()}  interventions '
                    f'{len(d.interventionNodes())}', cols),
              px, y, size=11, align='left', fill=app.grayText, font='monospace')
    y += 17
    for ln in _wrap('policy: ' + d.policy.describe(), cols):
        drawLabel(ln, px, y, size=10, align='left', fill=app.grayText,
                  font='monospace')
        y += 14

    # legend (each term in its own color, spaced so none overlap)
    y += 6
    drawLabel('legend', px, y, size=10, align='left', fill=app.grayText,
              font='monospace', bold=True)
    y += 15
    drawLabel('human', px, y, size=10, align='left', fill=app.accent,
              font='monospace', bold=True)
    drawLabel('algorithm', px + 70, y, size=10, align='left', fill=app.ink,
              font='monospace', bold=True)
    drawLabel('eligible', px + 160, y, size=10, align='left', fill=app.gray,
              font='monospace', bold=True)


# ----------------------------------------------------------------------
# CANVAS RENDERING
# ----------------------------------------------------------------------

def _drawShapeInRect(app, shape, ox, oy, sx, sy, color, width, fillRing=None):
    """Draw a shape mapped into a sub-rect via scale (sx, sy) + offset.
    ox/oy is the screen position of the sub-rect's model-origin mapping."""
    def tx(wx, wy):
        return (ox + (wx) * sx, oy + (wy) * sy)
    if shape.kind == 'circle':
        cx, cy, r = shape.worldCircle()
        px_, py_ = tx(cx, cy)
        if fillRing is not None:
            drawCircle(px_, py_, r * sx + 4, fill=None, border=fillRing,
                       borderWidth=1)
        drawCircle(px_, py_, r * sx, fill=None, border=color, borderWidth=width)
    else:
        pts = []
        for (wx, wy) in shape.worldPoints():
            a, b = tx(wx, wy)
            pts.extend([a, b])
        if fillRing is not None:
            drawPolygon(*pts, fill=None, border=fillRing, borderWidth=1)
        drawPolygon(*pts, fill=None, border=color, borderWidth=width)


def _boundsOf(shapes):
    minX = minY = maxX = maxY = None
    for s in shapes:
        if s.kind == 'circle':
            cx, cy, r = s.worldCircle()
            pts = [(cx - r, cy - r), (cx + r, cy + r)]
        else:
            pts = s.worldPoints()
        for (x, y) in pts:
            minX = x if minX is None else min(minX, x)
            minY = y if minY is None else min(minY, y)
            maxX = x if maxX is None else max(maxX, x)
            maxY = y if maxY is None else max(maxY, y)
    if minX is None:
        return (0, 0, 1, 1)
    return (minX, minY, maxX, maxY)


def _fitTransform(shapes, rx, ry, rw, rh, margin=0.72, maxScale=None):
    """Return (ox, oy, s) that fit `shapes` into screen rect (rx,ry,rw,rh)
    with generous padding. `margin` < 1 leaves breathing room so later
    generations have space; `maxScale` caps zoom so a single seed shape does
    not balloon to fill the canvas (keeps framing consistent as the
    composition grows)."""
    minX, minY, maxX, maxY = _boundsOf(shapes)
    bw = max(1e-6, maxX - minX)
    bh = max(1e-6, maxY - minY)
    s = min(rw / bw, rh / bh) * margin
    if maxScale is not None:
        s = min(s, maxScale)
    # center the bbox in the rect
    ox = rx + rw / 2 - ((minX + maxX) / 2) * s
    oy = ry + rh / 2 - ((minY + maxY) / 2) * s
    return ox, oy, s


def drawLabCanvas(app):
    """Replace the default canvas when the Lab tab is active."""
    L = ensureLab(app)
    drawRect(0, 0, app.canvasW, app.height, fill=app.paper)
    if L.mode == 'COMPARE':
        _drawCompare(app, L)
    else:
        _drawExplore(app, L)
    # panel divider (same as the original)
    drawRect(app.canvasW, 0, app.width - app.canvasW, app.height,
             fill=app.panelBg)
    drawLine(app.canvasW, 0, app.canvasW, app.height, fill=app.gray,
             lineWidth=1)
    _drawLabStatus(app, L)


def _drawLabStatus(app, L):
    if L.messageTimer > 0 and L.message:
        drawLabel(L.message, 20, app.height - 20, size=12, align='left',
                  fill=app.accent if 'human' in L.message else app.ink,
                  font='monospace')


# --- EXPLORE: big canvas + tree strip ---------------------------------

TREE_W = 230


def _exploreGeomRect(app):
    """Screen rect reserved for the Explore geometry (left of the tree)."""
    gw = app.canvasW - TREE_W
    gh = app.height - 56
    # (rx, ry, rw, rh) with padding; a header band occupies the top ~56px.
    return (28, 56, gw - 56, gh - 28)


def _exploreTransform(app, frontier):
    """The one transform used by BOTH the renderer and click hit-testing.
    maxScale=1.0 keeps a single seed at natural size (no runaway zoom); as the
    composition grows the fit scales down, keeping framing consistent."""
    rx, ry, rw, rh = _exploreGeomRect(app)
    return _fitTransform(frontier, rx, ry, rw, rh, margin=0.82, maxScale=1.0)


def _drawExplore(app, L):
    d = L.derivation
    node = d.current
    frontier = node.state
    eligible = set(d.eligibleShapeIds(L.ruleName))

    # geometry area (left of the tree strip)
    ox, oy, s = _exploreTransform(app, frontier)

    for shape in frontier:
        sel = shape.sid in L.selection
        elig = shape.sid in eligible
        if sel:
            color, width = app.accent, 2.6
        else:
            color, width = app.ink, 1.4
        ring = app.gray if (elig and not sel) else None
        _drawShapeInRect(app, shape, ox, oy, s, s, color, width, fillRing=ring)

    # header caption on the geometry area
    drawLabel('CURRENT DERIVATION FRONTIER', 20, 22, size=12, align='left',
              fill=app.grayText, font='monospace', bold=True)
    drawLabel(f'click shapes to select  .  rule to apply: {L.ruleName}',
              20, 40, size=11, align='left', fill=app.grayText,
              font='monospace')

    # tree strip
    _drawTreeStrip(app, L, *_treeStripRect(app))


def _collectTreeLayout(d):
    """Assign (depth, order) positions to every node for a simple tidy layout."""
    byDepth = {}
    for n in sorted(d.nodes.values(), key=lambda x: x.nid):
        byDepth.setdefault(n.depth, []).append(n)
    return byDepth


# The rect reserved for the derivation-tree strip in EXPLORE mode. Pure
# function of the canvas size, so the renderer and the click hit-tester agree.
def _treeStripRect(app):
    return (app.canvasW - TREE_W, 0, TREE_W, app.height)


# PURE: node id -> (x, y) screen position, derived only from the derivation
# and the strip rect. No side effects, no caching. Called by BOTH the renderer
# and the click handler so they stay in sync without storing anything on app.
def _treeNodePositions(d, rx, rw, rh):
    byDepth = _collectTreeLayout(d)
    maxDepth = max(byDepth.keys()) if byDepth else 0
    topY = 48
    botY = rh - 70
    rowH = (botY - topY) / max(1, maxDepth)
    pos = {}
    for depth, nodes in byDepth.items():
        y = topY + depth * rowH
        n = len(nodes)
        for i, node in enumerate(nodes):
            x = rx + 20 + (rw - 40) * ((i + 1) / (n + 1))
            pos[node.nid] = (x, y)
    return pos


def _drawTreeStrip(app, L, rx, ry, rw, rh):
    d = L.derivation
    drawRect(rx, ry, rw, rh, fill=app.panelBg)
    drawLine(rx, ry, rx, ry + rh, fill=app.gray, lineWidth=1)
    drawLabel('DERIVATION TREE', rx + 12, 22, size=11, align='left',
              fill=app.grayText, font='monospace', bold=True)

    pos = _treeNodePositions(d, rx, rw, rh)   # local only; no state written

    # edges first, colored by the CHILD's provenance (who drove the transition)
    for node in d.nodes.values():
        if node.parent is None:
            continue
        x1, y1 = pos[node.parent.nid]
        x2, y2 = pos[node.nid]
        color = app.accent if node.provenance == 'human' else app.gray
        drawLine(x1, y1, x2, y2, fill=color, lineWidth=2)

    # nodes
    for nid, (x, y) in pos.items():
        node = d.nodes[nid]
        if node.provenance == 'human':
            fill = app.accent
        elif node.provenance == 'seed':
            fill = app.ink
        else:
            fill = app.paper
        border = app.accent if node is d.current else app.ink
        bw = 3 if node is d.current else 1
        drawCircle(x, y, 7, fill=fill, border=border, borderWidth=bw)

    drawLabel('o current   * human', rx + 12, rh - 44, size=10, align='left',
              fill=app.grayText, font='monospace')
    drawLabel(f'nodes {len(d.nodes)}  leaves {d.branchCount()}',
              rx + 12, rh - 28, size=10, align='left', fill=app.grayText,
              font='monospace')


# --- COMPARE: three regimes side by side ------------------------------

def _drawCompare(app, L):
    drawLabel('RESEARCH WORKSPACE  .  COMPARATIVE DERIVATION',
              20, 22, size=13, align='left', fill=app.ink, font='monospace',
              bold=True)

    runs = L.runs
    if not runs:
        drawLabel("press 'run all three regimes' to populate the comparison",
                  app.canvasW / 2, app.height / 2, size=13, fill=app.grayText,
                  font='monospace')
        return

    names = [r for r in REGIMES if r in runs]
    cols = len(names)
    gap = 16
    top = 44
    colW = (app.canvasW - (cols + 1) * gap) / cols
    geomH = app.height * 0.46
    treeH = app.height * 0.20

    diffs = lab.experimentToDict(runs)['pairwiseDifference']

    for ci, name in enumerate(names):
        d = runs[name]
        cx = gap + ci * (colW + gap)

        # column title + provenance-colored underline
        drawLabel(name.upper(), cx + colW / 2, top, size=13, fill=app.ink,
                  font='monospace', bold=True)
        drawLine(cx, top + 14, cx + colW, top + 14, fill=app.gray, lineWidth=1)

        # final composition
        gy = top + 24
        ox, oy, s = _fitTransform(d.current.state, cx, gy, colW, geomH)
        for shape in d.current.state:
            _drawShapeInRect(app, shape, ox, oy, s, s, app.ink, 1.2)

        # mini derivation tree beneath
        ty = gy + geomH + 10
        _drawMiniTree(app, d, cx, ty, colW, treeH)

        # metrics block
        m = lab.pathMetrics(d.current)
        my = ty + treeH + 12
        lines = [
            f'depth {m["depth"]}   shapes {m["shapeCount"]}',
            f'human {m["humanDecisions"]}   algo {m["algorithmDecisions"]}',
            f'branches {d.branchCount()}',
            'rules: ' + ' '.join(m['ruleSequence'][-5:]),
        ]
        if m['interventionDepths']:
            lines.append('intervene@ ' + ','.join(str(x) for x in m['interventionDepths']))
        yy = my
        for ln in lines:
            drawLabel(ln, cx + 4, yy, size=10, align='left', fill=app.grayText,
                      font='monospace')
            yy += 15

    # pairwise differences along the bottom
    yb = app.height - 20
    parts = []
    for pair, dd in diffs.items():
        parts.append(f'{pair}: dist={dd["centroidDistance"]} '
                     f'jac={dd["signatureJaccard"]} dN={dd["countDelta"]}')
    drawLabel('  |  '.join(parts), 20, yb, size=10, align='left',
              fill=app.ink, font='monospace')


def _drawMiniTree(app, d, rx, ry, rw, rh):
    drawRect(rx, ry, rw, rh, fill=app.panelBg, border=app.dim, borderWidth=1)
    byDepth = {}
    for n in sorted(d.nodes.values(), key=lambda x: x.nid):
        byDepth.setdefault(n.depth, []).append(n)
    maxDepth = max(byDepth.keys()) if byDepth else 0
    topY = ry + 10
    botY = ry + rh - 10
    rowH = (botY - topY) / max(1, maxDepth)
    pos = {}
    for depth, nodes in byDepth.items():
        y = topY + depth * rowH
        n = len(nodes)
        for i, node in enumerate(nodes):
            x = rx + 10 + (rw - 20) * ((i + 1) / (n + 1))
            pos[node.nid] = (x, y)
    for node in d.nodes.values():
        if node.parent is None:
            continue
        x1, y1 = pos[node.parent.nid]
        x2, y2 = pos[node.nid]
        color = app.accent if node.provenance == 'human' else app.gray
        drawLine(x1, y1, x2, y2, fill=color, lineWidth=2)
    for nid, (x, y) in pos.items():
        node = d.nodes[nid]
        fill = app.accent if node.provenance == 'human' else (
            app.ink if node.provenance == 'seed' else app.paper)
        drawCircle(x, y, 4, fill=fill, border=app.ink, borderWidth=1)


# ----------------------------------------------------------------------
# MOUSE: shape selection (EXPLORE) + tree node jump
# ----------------------------------------------------------------------

def labCanvasClick(app, mx, my):
    """Handle a click on the Lab canvas. Returns True if consumed."""
    L = ensureLab(app)
    if L.mode != 'EXPLORE':
        return False
    if mx >= app.canvasW:
        return False

    # tree strip hit-test (jump to node). Recompute positions with the SAME
    # pure function the renderer uses - no cached state is read or written.
    rx, ry, rw, rh = _treeStripRect(app)
    treePos = _treeNodePositions(L.derivation, rx, rw, rh)
    for nid, (x, y) in treePos.items():
        if (mx - x) ** 2 + (my - y) ** 2 <= 100:   # within ~10px
            L.derivation.jumpTo(nid)
            L.selection = set()
            L.notify(app, f'jumped to node {nid} (depth {L.derivation.current.depth})')
            return True

    # geometry area: toggle shape selection. Use the SAME transform the
    # renderer used (via _exploreTransform) so clicks land on what is drawn.
    d = L.derivation
    frontier = d.current.state
    gw = app.canvasW - TREE_W
    if mx >= gw:
        return False
    ox, oy, s = _exploreTransform(app, frontier)
    # invert the transform to model space
    wx = (mx - ox) / s
    wy = (my - oy) / s
    hit = None
    for shape in frontier:
        if shape.containsPoint(wx, wy):
            hit = shape          # keep last (topmost drawn) under cursor
    if hit is not None:
        if hit.sid in L.selection:
            L.selection.discard(hit.sid)
        else:
            L.selection.add(hit.sid)
        return True
    return False


def labStep(app):
    """Timer hook: fade the Lab status message."""
    L = getattr(app, 'lab', None)
    if L is not None and L.messageTimer > 0:
        L.messageTimer -= 1
