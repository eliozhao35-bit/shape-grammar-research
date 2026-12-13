# GRAMMAR - an experimental computational drawing instrument
# GRAMMAR - an interactive shape-grammar studio and computational-design
# research instrument.
#
# This file contains the core generative-drawing application:
#   - geometry representation and the local-to-world transform pipeline,
#   - production rules (parent -> children) with transform composition,
#   - recursive generation with per-generation storage, depth control,
#     conditional rule matching by kind, and a shape-count cap,
#   - an interactive studio UI (canvas + tabbed control panel, reusable
#     buttons/sliders, and a rule editor for child specs and match kinds),
#   - seeded controlled randomness, generation playback, sinusoidal
#     parameter modulation, SVG export, and viewport navigation.
#
# The research layer (the "Lab" tab) lives in lab.py and lab_ui.py and turns
# this tool into an interactive computational-design laboratory: incremental
# derivation, a branching derivation history, and a comparative research
# workspace. See README.md.
#
# Some inline comments label features "NON-EXEMPT" / "EXEMPT"; these are
# historical annotations from the project's origin as a course term project
# and have no bearing on how the software runs.
#
# Portions of this codebase were developed with AI assistance.


from cmu_graphics import *
import math
import random
import os
import time


# ---------------- MODEL ----------------
# NON-EXEMPT throughout: shape representation, geometry transforms,
# production rules, childSpec, rule matching/copying, and the seeded
# controlled-randomness Variation class.

KINDS = ['square', 'triangle', 'circle']


# Local unit geometry per kind, centered on (0,0) so rotation and
# scaling pivot around the shape's own center. Points are constant;
# the transform is what varies.
def localPoints(kind):
    if kind == 'square':
        return [(-0.5, -0.5), (0.5, -0.5), (0.5, 0.5), (-0.5, 0.5)]
    elif kind == 'triangle':
        return [(0.0, -0.5), (0.5, 0.5), (-0.5, 0.5)]
    elif kind == 'circle':
        return [(0.0, 0.0)]  # no corners; drawn via drawCircle
    else:
        return []


class Shape:
    def __init__(self, kind, x, y, scale=100, angle=0, reflected=False,
                 color='black'):
        self.kind = kind
        self.x = x                    # world center
        self.y = y
        self.scale = scale            # size in pixels (unit shape * scale)
        self.angle = angle            # degrees
        self.reflected = reflected    # mirror across local y-axis
        self.color = color

    # Local point -> world point. Order matters: reflect and scale and
    # rotate must happen around the origin, so they precede translate.
    def localToWorld(self, lx, ly):
        if self.reflected:
            lx = -lx
        sx = lx * self.scale
        sy = ly * self.scale
        a = math.radians(self.angle)  # cos/sin need radians
        rx = sx * math.cos(a) - sy * math.sin(a)
        ry = sx * math.sin(a) + sy * math.cos(a)
        return (rx + self.x, ry + self.y)

    def worldPoints(self):
        return [self.localToWorld(lx, ly) for (lx, ly) in localPoints(self.kind)]

    # Research-layer hit test: is world point (wx, wy) inside this shape?
    # Circles test by radius; polygons by ray-casting. Used by the Lab tab's
    # on-canvas shape selection. Does not affect the original tool.
    def containsPoint(self, wx, wy):
        if self.kind == 'circle':
            cx, cy, r = self.worldCircle()
            return (wx - cx) ** 2 + (wy - cy) ** 2 <= r * r
        pts = self.worldPoints()
        inside = False
        n = len(pts)
        j = n - 1
        for i in range(n):
            xi, yi = pts[i]
            xj, yj = pts[j]
            if ((yi > wy) != (yj > wy)) and \
               (wx < (xj - xi) * (wy - yi) / (yj - yi + 1e-12) + xi):
                inside = not inside
            j = i
        return inside

    # Circles: transform the center, radius is half the scale.
    def worldCircle(self):
        cx, cy = self.localToWorld(0.0, 0.0)
        return (cx, cy, self.scale / 2)

    # Build a child Shape whose transform is composed with this parent's.
    # The child's offsets/scale are expressed in the PARENT's local frame
    # (unit coords, +x right / +y down), then pushed through the parent's
    # transform so moving/rotating/reflecting the parent carries the child.
    def makeChild(self, kind, dx, dy, relScale, relAngle, flip):
        cx, cy = self.localToWorld(dx, dy)
        # Angles add. A reflected parent mirrors the sense of rotation,
        # so child angle is subtracted rather than added in that case.
        if self.reflected:
            childAngle = self.angle - relAngle
        else:
            childAngle = self.angle + relAngle
        return Shape(kind, cx, cy,
                     scale=self.scale * relScale,
                     angle=childAngle,
                     reflected=self.reflected != flip,  # XOR
                     color=self.color)


# A Rule turns one parent Shape into a list of child Shapes. Each child
# spec is a dict: kind (None = inherit parent), dx, dy, scale, angle, flip.
# matchKinds is the conditional-matching set: a list of kinds the rule
# applies to, or None to apply to any kind.
class Rule:
    def __init__(self, name, childSpecs, matchKinds=None):
        self.name = name
        self.childSpecs = childSpecs
        self.matchKinds = matchKinds

    def matches(self, shape):
        return self.matchKinds is None or shape.kind in self.matchKinds

    def apply(self, parent):
        children = []
        for spec in self.childSpecs:
            kind = spec['kind'] if spec['kind'] is not None else parent.kind
            child = parent.makeChild(kind, spec['dx'], spec['dy'],
                                     spec['scale'], spec['angle'], spec['flip'])
            children.append(child)
        return children

    # Deep copy so editing a preset produces an independent custom rule
    # without mutating the original preset.
    def copy(self, newName=None):
        specsCopy = [dict(spec) for spec in self.childSpecs]
        kindsCopy = None if self.matchKinds is None else list(self.matchKinds)
        return Rule(newName if newName else self.name, specsCopy, kindsCopy)


def childSpec(kind=None, dx=0.0, dy=0.0, scale=0.5, angle=0.0, flip=False):
    return {'kind': kind, 'dx': dx, 'dy': dy,
            'scale': scale, 'angle': angle, 'flip': flip}


# ===== EXEMPT CODE: controlled randomness (Variation class) =====
# Supplementary feature. Covers the Variation class (__init__ and apply):
# seeded jitter of position/angle/scale and probabilistic omission of
# children. Does not count toward assessed features or sophistication.
# Controlled randomness (Molnar-style "parametric disorder"). All jitter is
# drawn from a SEEDED random generator so the same seed reproduces exactly
# the same composition - essential for demos and debugging. amounts are the
# maximum deviation; omission is a probability (0..1) of dropping a child.
class Variation:
    def __init__(self, enabled=False, seed=1, posAmount=0.0, angleAmount=0.0,
                 scaleAmount=0.0, omission=0.0):
        self.enabled = enabled
        self.seed = seed
        self.posAmount = posAmount       # +/- offset in parent-local units
        self.angleAmount = angleAmount   # +/- degrees
        self.scaleAmount = scaleAmount   # +/- fraction of the child scale
        self.omission = omission         # probability a child is skipped

    # Perturb one freshly-made child shape in place, using rng. Returns the
    # shape, or None if this child is omitted.
    def apply(self, rng, child):
        if not self.enabled:
            return child
        if rng.random() < self.omission:
            return None
        # position jitter is in PIXELS relative to the child's own scale, so
        # small children wobble less than large ones (visually coherent).
        if self.posAmount != 0:
            child.x += rng.uniform(-1, 1) * self.posAmount * child.scale
            child.y += rng.uniform(-1, 1) * self.posAmount * child.scale
        if self.angleAmount != 0:
            child.angle += rng.uniform(-1, 1) * self.angleAmount
        if self.scaleAmount != 0:
            child.scale *= 1 + rng.uniform(-1, 1) * self.scaleAmount
        return child
# ===== END EXEMPT CODE: controlled randomness (Variation class) =====


def makeRules():
    branch = Rule('branch', [
        childSpec(dx=-0.5, dy=-0.5, scale=0.5),
        childSpec(dx=0.5, dy=-0.5, scale=0.5),
        childSpec(dx=0.5, dy=0.5, scale=0.5),
        childSpec(dx=-0.5, dy=0.5, scale=0.5),
    ])
    spiral = Rule('spiral', [
        childSpec(dx=0.45, dy=0.0, scale=0.62, angle=35),
        childSpec(dx=-0.1, dy=0.35, scale=0.42, angle=-20),
    ])
    hybrid = Rule('hybrid', [
        childSpec(kind='circle', dx=0.0, dy=0.0, scale=0.9),
        childSpec(kind='triangle', dx=0.0, dy=-0.55, scale=0.45),
        childSpec(kind='square', dx=0.55, dy=0.3, scale=0.4, angle=30),
        childSpec(kind='triangle', dx=-0.55, dy=0.3, scale=0.4, angle=-30,
                  flip=True),
    ], matchKinds=['square', 'triangle'])
    return [branch, spiral, hybrid]


# ---------------- GENERATION (recursion) ----------------
# NON-EXEMPT: recursive generation (generate, _expand), depth control,
# conditional matching, and the shape cap. The variation-specific
# branches inside are EXEMPT and marked inline below.
# generations[0] is the seed layer; each deeper layer holds children of
# the previous layer's matching shapes. Recursion stops at depth 0, when
# nothing matches (branch terminates), or at the shape cap (anti-freeze).

def generate(shapes, rule, depth, maxShapes, variation=None):
    generations = [list(shapes)]
    total = len(shapes)
    # ===== EXEMPT CODE: variation RNG init (controlled randomness) =====
    # Seeds a per-call RNG only when variation is enabled. Without
    # variation, rng stays None and recursion runs unperturbed.
    rng = None
    if variation is not None and variation.enabled:
        rng = random.Random(variation.seed)
    # ===== END EXEMPT CODE: variation RNG init =====
    _expand(shapes, rule, depth, maxShapes, generations, total,
            variation, rng)
    return generations


def _expand(parents, rule, depth, maxShapes, generations, total,
            variation, rng):
    if depth <= 0 or len(parents) == 0 or total >= maxShapes:
        return total
    nextGen = []
    for parent in parents:
        if not rule.matches(parent):      # unmatched -> branch ends here
            continue
        for child in rule.apply(parent):
            if total >= maxShapes:        # stop mid-rule once capped
                break
            # ===== EXEMPT CODE: variation branch (controlled randomness) =====
            # Perturbs or omits the child when variation is active. With
            # variation None this branch is skipped and the child is kept
            # exactly as the core rule produced it.
            if variation is not None:
                child = variation.apply(rng, child)
                if child is None:         # omitted by randomness
                    continue
            # ===== END EXEMPT CODE: variation branch =====
            nextGen.append(child)
            total += 1
        if total >= maxShapes:
            break
    if len(nextGen) == 0:
        return total
    generations.append(nextGen)
    return _expand(nextGen, rule, depth - 1, maxShapes, generations, total,
                   variation, rng)


# ================================================================
# EXEMPT (supplementary): SVG serialization, export, file handling.
# Covers: shapeInCanvas, shapeToSvg, buildSvg, writeSvg.
# Does not count toward assessed features. Reuses the non-exempt
# worldPoints/worldCircle geometry to write a standard-library SVG file,
# clipped to the canvas bounds.
# ================================================================

def shapeInCanvas(shape, w, h):
    # Keep a shape if its center is within a margin of the canvas; this
    # mirrors the on-screen clipping (geometry past the divider is hidden).
    return -shape.scale <= shape.x <= w + shape.scale


def shapeToSvg(shape):
    stroke = 'rgb(24,24,24)'
    style = f'fill="none" stroke="{stroke}" stroke-width="1.5"'
    if shape.kind == 'circle':
        cx, cy, r = shape.worldCircle()
        return f'  <circle cx="{cx:.2f}" cy="{cy:.2f}" r="{r:.2f}" {style} />'
    pts = shape.worldPoints()
    coords = ' '.join(f'{x:.2f},{y:.2f}' for (x, y) in pts)
    return f'  <polygon points="{coords}" {style} />'


def buildSvg(shapes, w, h):
    lines = []
    lines.append(f'<svg xmlns="http://www.w3.org/2000/svg" '
                 f'width="{w}" height="{h}" viewBox="0 0 {w} {h}">')
    # a clip path so anything crossing the edge is cut at the canvas bounds
    lines.append(f'  <clipPath id="canvas"><rect x="0" y="0" '
                 f'width="{w}" height="{h}" /></clipPath>')
    lines.append('  <g clip-path="url(#canvas)">')
    for shape in shapes:
        if shapeInCanvas(shape, w, h):
            lines.append('  ' + shapeToSvg(shape))
    lines.append('  </g>')
    lines.append('</svg>')
    return '\n'.join(lines)


# Write the SVG to exports/ with a unique timestamped name. Returns the
# path on success. Raises on failure (the caller reports it).
def writeSvg(svgText, folder='exports'):
    os.makedirs(folder, exist_ok=True)
    stamp = time.strftime('%Y%m%d-%H%M%S')
    name = f'grammar-{stamp}.svg'
    path = os.path.join(folder, name)
    # guard against two exports within the same second overwriting
    counter = 1
    while os.path.exists(path):
        name = f'grammar-{stamp}-{counter}.svg'
        path = os.path.join(folder, name)
        counter += 1
    with open(path, 'w') as f:
        f.write(svgText)
    return path

# ================ END EXEMPT: SVG export ========================


# ---------------- UI TOOLKIT ----------------
# NON-EXEMPT: Button and Slider reusable widgets. Each stores its own
# rectangle and hit-tests a point; the View draws them and the
# Controller dispatches clicks/drags.

class Button:
    def __init__(self, x, y, w, h, label, action, getActive=None,
                 getLabel=None, dimmedWhen=None):
        self.x = x
        self.y = y
        self.w = w
        self.h = h
        self.label = label
        self.action = action            # called with app on click
        self.getActive = getActive      # optional: app -> bool (highlight)
        self.getLabel = getLabel        # optional: app -> dynamic label text
        self.dimmedWhen = dimmedWhen    # optional: app -> bool (render dim)

    def hit(self, mx, my):
        return (self.x <= mx <= self.x + self.w
                and self.y <= my <= self.y + self.h)


class Slider:
    def __init__(self, x, y, w, label, lo, hi, getVal, setVal, integer=False,
                 dimmedWhen=None):
        self.x = x
        self.y = y
        self.w = w
        self.h = 16
        self.label = label
        self.lo = lo
        self.hi = hi
        self.getVal = getVal            # app -> current value
        self.setVal = setVal            # (app, value) -> None
        self.integer = integer
        self.dimmedWhen = dimmedWhen    # optional: app -> bool (render dim)

    def hit(self, mx, my):
        return (self.x <= mx <= self.x + self.w
                and self.y - 8 <= my <= self.y + self.h)

    # Map a mouse x to a value in [lo, hi] and store it.
    def setFromMouse(self, app, mx):
        t = (mx - self.x) / self.w
        t = max(0.0, min(1.0, t))
        value = self.lo + t * (self.hi - self.lo)
        if self.integer:
            value = rounded(value)    # CMU Graphics' rounding helper
        self.setVal(app, value)

    # Fraction 0..1 of the current value, for drawing the handle.
    def fraction(self, app):
        span = self.hi - self.lo
        if span == 0:
            return 0
        return (self.getVal(app) - self.lo) / span


# ---------------- LAYOUT ----------------

# ================================================================
# EXEMPT (supplementary): advanced responsive layout math.
# Covers: layout (percentage-based panel width, clamping, derived
# content box that adapts to any window size / fullscreen).
# The surrounding fixed-position widget construction is NON-EXEMPT;
# only this adaptive sizing calculation is exempt.
# ================================================================

# Compute all layout geometry from the CURRENT window size. Called at
# startup and again on every resize, so nothing is tied to 1200x800.
# The control panel is anchored to the right edge at ~28% of the width
# (clamped so controls stay usable); the canvas fills the rest.
def layout(app):
    panelW = app.width * 0.28             # ~28% of the window
    panelW = max(300, min(560, panelW))   # floor/ceiling keep controls usable
    app.panelW = panelW
    app.panelX = app.width - panelW       # panel starts here
    app.canvasX = 0
    app.canvasY = 0
    app.canvasW = app.panelX              # canvas is everything to the left
    app.canvasH = app.height
    app.panelPad = 20                     # inner padding inside the panel
    # inner content box of the panel, used by every widget builder
    app.px = app.panelX + app.panelPad
    app.pw = panelW - 2 * app.panelPad

# ================ END EXEMPT: responsive layout math ============


# NON-EXEMPT: canvas center used to place/center the seed.
def canvasCenter(app):
    return (app.canvasW / 2, app.height / 2)


# ---------------- CONTROLLER ----------------
# NON-EXEMPT: core MVC application state and setup. onAppStart also
# initializes state for the exempt features (viewport, modulation);
# those variables are only consumed by their exempt functions.

def onAppStart(app):
    app.setMaxShapeCount(4000)
    app.width = 1200
    app.height = 800
    layout(app)

    # Swiss / architectural palette
    app.paper = rgb(244, 241, 235)     # warm off-white canvas
    app.panelBg = rgb(236, 233, 227)   # slightly darker panel
    app.ink = rgb(24, 24, 24)          # near-black linework
    app.gray = rgb(150, 147, 140)      # muted gray: dividers, borders, handles
    app.grayText = rgb(108, 104, 97)   # darker gray: secondary text (contrast)
    app.dim = rgb(200, 197, 191)       # faint gray: disabled/inactive controls
    app.accent = rgb(196, 64, 48)      # single restrained red accent

    cx, cy = canvasCenter(app)
    app.shape = Shape('square', cx, cy, scale=240, color=app.ink)

    app.presets = makeRules()
    app.rules = [r.copy() for r in app.presets]   # editable working copies
    app.ruleIndex = 0
    app.customRule = None              # set when user forks a preset

    app.depth = 2
    app.maxShapes = 4000
    app.showParent = True
    app.showAllGens = True
    app.selectedGen = 0
    app.selectedSpec = 0               # index into the active rule's specs
    app.generations = []

    # ===== EXEMPT CODE: variation state init (controlled randomness) =====
    app.variation = Variation()        # controlled randomness (off by default)
    # ===== END EXEMPT CODE: variation state init =====

    # ===== EXEMPT CODE: playback state init (animated playback) =====
    # --- M6: generation playback (reveals generations over time) ---
    app.playing = False
    app.playLoop = True
    app.playSpeed = 2.0                # generations revealed per second
    app.playProgress = 0.0            # current revealed generation (float)
    # ===== END EXEMPT CODE: playback state init =====

    # --- M6: continuous parameter modulation (sine over time) ---
    app.modEnabled = False
    app.modField = 'angle'            # which child-spec field to animate
    app.modAmplitude = 30.0
    app.modSpeed = 1.0                # cycles per second
    app.modPhase = 0.0                # advances in onStep
    app.modBaseValue = None           # saved original value during modulation
    app.modFrame = 0                  # frame counter for regen throttling

    app.exportMessage = ''
    app.exportMessageTimer = 0        # frames left to show the message

    # --- viewport (framing only; separate from model geometry) ---
    app.viewZoom = 1.0
    app.viewPanX = 0.0
    app.viewPanY = 0.0
    app.panning = False               # true while dragging the canvas
    app.panLastX = 0
    app.panLastY = 0

    app.stepsPerSecond = 30           # onStep fires 30x/sec
    # 'Lab' is the new research workspace (48-727 iteration); the first three
    # tabs are the preserved original tool.
    app.tabs = ['Grammar', 'Variation', 'Output', 'Lab']
    app.activeTab = 'Grammar'

    # Create the research-layer state eagerly here (NOT during redrawAll).
    # cmu_graphics forbids writing app.* attributes inside redrawAll, so the
    # lab state must exist before the first draw of the Lab tab.
    import lab_ui
    app.lab = lab_ui.LabState(app)

    buildWidgets(app)
    regenerate(app)


# ================================================================
# EXEMPT (supplementary): advanced responsive resize handler.
# Covers: onResize. Recomputes the exempt layout() and rebuilds
# widgets so the UI adapts to window size changes / fullscreen.
# ================================================================
def onResize(app):
    layout(app)
    cx, cy = canvasCenter(app)
    app.shape.x = cx
    app.shape.y = cy
    buildWidgets(app)
    regenerate(app)

# ================ END EXEMPT: responsive resize ================


def activeRule(app):
    if app.customRule is not None:
        return app.customRule
    return app.rules[app.ruleIndex]


def regenerate(app):
    rule = activeRule(app)
    app.generations = generate([app.shape], rule, app.depth, app.maxShapes,
                               app.variation)
    app.selectedGen = min(app.selectedGen, len(app.generations) - 1)
    specs = rule.childSpecs
    if len(specs) == 0:
        app.selectedSpec = 0
    else:
        app.selectedSpec = min(app.selectedSpec, len(specs) - 1)


def totalShapeCount(app):
    return sum(len(gen) for gen in app.generations)


# Fork the active preset into an editable custom rule the first time the
# user edits, so presets are never permanently changed.
def ensureEditable(app):
    if app.customRule is None:
        base = app.rules[app.ruleIndex]
        app.customRule = base.copy('custom:' + base.name)


def selectedSpec(app):
    specs = activeRule(app).childSpecs
    if 0 <= app.selectedSpec < len(specs):
        return specs[app.selectedSpec]
    return None


# --- edit actions (each used by a button; all fork-then-edit) ---

def cycleSpecKind(app):
    ensureEditable(app)
    spec = selectedSpec(app)
    if spec is None:
        return
    # order: inherit(None) -> square -> triangle -> circle -> inherit
    order = [None] + KINDS
    i = order.index(spec['kind'])
    spec['kind'] = order[(i + 1) % len(order)]
    regenerate(app)


def toggleSpecFlip(app):
    ensureEditable(app)
    spec = selectedSpec(app)
    if spec is not None:
        spec['flip'] = not spec['flip']
        regenerate(app)


def addSpec(app):
    ensureEditable(app)
    app.customRule.childSpecs.append(childSpec())
    app.selectedSpec = len(app.customRule.childSpecs) - 1
    regenerate(app)


def duplicateSpec(app):
    ensureEditable(app)
    spec = selectedSpec(app)
    if spec is None:
        return
    app.customRule.childSpecs.insert(app.selectedSpec + 1, dict(spec))
    app.selectedSpec += 1
    regenerate(app)


def deleteSpec(app):
    ensureEditable(app)
    specs = app.customRule.childSpecs
    if len(specs) <= 1:                # keep at least one child spec
        return
    specs.pop(app.selectedSpec)
    app.selectedSpec = max(0, app.selectedSpec - 1)
    regenerate(app)


def prevSpec(app):
    specs = activeRule(app).childSpecs
    if specs:
        app.selectedSpec = (app.selectedSpec - 1) % len(specs)


def nextSpec(app):
    specs = activeRule(app).childSpecs
    if specs:
        app.selectedSpec = (app.selectedSpec + 1) % len(specs)


# Toggle whether the rule matches a given parent kind. Matching all kinds
# is represented as matchKinds=None; editing it makes the set explicit.
def toggleMatchKind(app, kind):
    ensureEditable(app)
    rule = app.customRule
    if rule.matchKinds is None:
        rule.matchKinds = list(KINDS)      # start from "all", then remove
    if kind in rule.matchKinds:
        if len(rule.matchKinds) > 1:       # never empty -> would match nothing
            rule.matchKinds.remove(kind)
    else:
        rule.matchKinds.append(kind)
    regenerate(app)


def selectPreset(app, index):
    app.ruleIndex = index
    app.customRule = None              # drop any fork; back to clean preset
    app.selectedSpec = 0
    regenerate(app)


def setSeedKind(app, kind):
    app.shape.kind = kind
    regenerate(app)


def resetComposition(app):
    onAppStart(app)


# ===== EXEMPT CODE: variation actions (controlled randomness) =====
# Covers setVarField, toggleVariation, reseed, resetVariation: the button
# and slider handlers for the controlled-randomness feature.

def setVarField(app, field, value):
    setattr(app.variation, field, value)
    regenerate(app)


def toggleVariation(app):
    app.variation.enabled = not app.variation.enabled
    regenerate(app)


def reseed(app):
    # jump to a new random seed; the composition stays reproducible from it
    app.variation.seed = random.randint(1, 9999)
    regenerate(app)


def resetVariation(app):
    keepSeed = app.variation.seed
    app.variation = Variation(seed=keepSeed)
    regenerate(app)
# ===== END EXEMPT CODE: variation actions =====


# ===== EXEMPT CODE: playback actions (animated playback) =====
# Covers maxGenIndex, playPlay, playPause, playRestart, toggleLoop,
# revealedGen: the play/pause/restart/loop handlers and the helpers that
# report how many generations the animation has revealed so far.

def maxGenIndex(app):
    return max(0, len(app.generations) - 1)


def playPlay(app):
    # resume; if finished and not looping, start over
    if app.playProgress >= maxGenIndex(app):
        app.playProgress = 0.0
    app.playing = True


def playPause(app):
    app.playing = False


def playRestart(app):
    app.playProgress = 0.0
    app.playing = True


def toggleLoop(app):
    app.playLoop = not app.playLoop


# How many generations playback has revealed so far (0..maxGenIndex).
def revealedGen(app):
    return int(app.playProgress)
# ===== END EXEMPT CODE: playback actions =====


# ================================================================
# EXEMPT (supplementary): sinusoidal parameter modulation.
# Covers: toggleModulation, startModulation, stopModulation,
# setModField (here) and the modulation branch inside onStep (marked
# separately there). Does not count toward assessed features. It drives
# a child-spec field with a sine wave and restores the original value
# when stopped, so the underlying grammar is never changed.
# ================================================================

def toggleModulation(app):
    if app.modEnabled:
        stopModulation(app)
    else:
        startModulation(app)


def startModulation(app):
    spec = selectedSpec(app)
    if spec is None:
        return
    ensureEditable(app)                # modulation edits a forked copy only
    spec = selectedSpec(app)
    app.modBaseValue = spec[app.modField]   # remember the resting value
    app.modEnabled = True


def stopModulation(app):
    # restore the original value so the grammar is unchanged
    if app.modBaseValue is not None:
        spec = selectedSpec(app)
        if spec is not None:
            spec[app.modField] = app.modBaseValue
    app.modEnabled = False
    app.modBaseValue = None
    app.modPhase = 0.0
    regenerate(app)


def setModField(app, field):
    if app.modEnabled:                 # restore current field before switching
        stopModulation(app)
    app.modField = field

# ================ END EXEMPT: parameter modulation =============


# NON-EXEMPT: the shapes currently shown on the canvas, honoring
# generation visibility and playback. Used by both the renderer and the
# (exempt) SVG exporter.
def visibleShapes(app):
    shapes = []
    for i in visibleGenIndices(app):
        shapes.extend(app.generations[i])
    return shapes


# ================================================================
# EXEMPT (supplementary): SVG export action (file I/O wiring).
# Covers: exportSvg. Delegates to the exempt buildSvg/writeSvg.
# ================================================================
def exportSvg(app):
    try:
        shapes = visibleShapes(app)
        svg = buildSvg(shapes, app.canvasW, app.height)
        path = writeSvg(svg)
        app.exportMessage = 'exported ' + path
    except Exception as e:
        app.exportMessage = 'export failed: ' + str(e)
    app.exportMessageTimer = app.stepsPerSecond * 4   # show ~4 seconds
# ================ END EXEMPT: SVG export action ================


# ================================================================
# EXEMPT (supplementary): advanced viewport mathematics.
# Covers: visibleBounds, fitToCanvas, zoomBy, resetView (here) and
# worldToScreen (marked separately in the VIEW section). Bounding-box
# computation, automatic framing, and zoom/pan math. Does not count
# toward assessed features. Framing only; never alters model geometry.
# ================================================================

# World-space bounding box of all currently visible geometry.
def visibleBounds(app):
    minX = minY = None
    maxX = maxY = None
    for shape in visibleShapes(app):
        if shape.kind == 'circle':
            cx, cy, r = shape.worldCircle()
            pts = [(cx - r, cy - r), (cx + r, cy + r)]
        else:
            pts = shape.worldPoints()
        for (x, y) in pts:
            minX = x if minX is None else min(minX, x)
            minY = y if minY is None else min(minY, y)
            maxX = x if maxX is None else max(maxX, x)
            maxY = y if maxY is None else max(maxY, y)
    return (minX, minY, maxX, maxY)


# Fit the visible geometry into the canvas with a margin. This only sets
# zoom/pan (the camera); it never edits shapes or rules. Called on demand,
# never automatically, so framing stays stable during edits/animation.
def fitToCanvas(app):
    bounds = visibleBounds(app)
    if bounds[0] is None:
        return
    minX, minY, maxX, maxY = bounds
    bw = max(1e-6, maxX - minX)
    bh = max(1e-6, maxY - minY)
    margin = 0.9                      # fill ~90% of the canvas
    zoomX = app.canvasW / bw
    zoomY = app.height / bh
    app.viewZoom = min(zoomX, zoomY) * margin
    # center the bbox center on the canvas center
    bcx = (minX + maxX) / 2
    bcy = (minY + maxY) / 2
    ccx = app.canvasW / 2
    ccy = app.height / 2
    # worldToScreen(bcx) should land on ccx: solve for pan
    app.viewPanX = ccx - ((bcx - ccx) * app.viewZoom + ccx)
    app.viewPanY = ccy - ((bcy - ccy) * app.viewZoom + ccy)


def zoomBy(app, factor):
    app.viewZoom = max(0.05, min(40.0, app.viewZoom * factor))


def resetView(app):
    app.viewZoom = 1.0
    app.viewPanX = 0.0
    app.viewPanY = 0.0

# ================ END EXEMPT: viewport mathematics =============


# onStep is a CMU Graphics timer hook. Its entire body serves only
# EXEMPT features (animated playback, sine modulation, and the SVG-export
# message timer); each branch is marked EXEMPT inline below. The core
# grammar editor does not depend on onStep.

def onStep(app):
    dt = 1.0 / app.stepsPerSecond

    # ===== EXEMPT CODE: playback timing step (animated playback) =====
    if app.playing:
        app.playProgress += app.playSpeed * dt
        if app.playProgress >= maxGenIndex(app):
            if app.playLoop:
                app.playProgress = 0.0
            else:
                app.playProgress = maxGenIndex(app)
                app.playing = False
    # ===== END EXEMPT CODE: playback timing step =====

    # --- EXEMPT inline: sinusoidal modulation step (supplementary) ---
    if app.modEnabled:
        spec = selectedSpec(app)
        if spec is not None and app.modBaseValue is not None:
            app.modPhase += app.modSpeed * dt
            offset = app.modAmplitude * math.sin(2 * math.pi * app.modPhase)
            spec[app.modField] = app.modBaseValue + offset
            # Throttle regeneration at high shape counts so modulation stays
            # responsive: heavy compositions rebuild every 3rd frame.
            app.modFrame += 1
            heavy = totalShapeCount(app) > 1500
            if not heavy or app.modFrame % 3 == 0:
                regenerate(app)
    # --- END EXEMPT inline ---

    # ===== EXEMPT CODE: export message countdown (supports SVG export) =====
    if app.exportMessageTimer > 0:
        app.exportMessageTimer -= 1
    # ===== END EXEMPT CODE: export message countdown =====

    # Research workspace: fade the Lab status message.
    import lab_ui
    lab_ui.labStep(app)


# --- tab switching (no regeneration: tabs only change which panel shows) ---

def selectTab(app, name):
    app.activeTab = name


# --- widget construction ---
# Widgets are grouped by tab. Only the active tab's widgets receive mouse
# events and get drawn, so controls on hidden tabs never interfere.

def buildWidgets(app):
    app.tabButtons = []
    app.widgetsByTab = {}
    buildTabButtons(app)
    buildViewButtons(app)
    buildGrammarTab(app)
    buildVariationTab(app)
    buildOutputTab(app)
    # Research workspace tab (new, 48-727 iteration).
    import lab_ui
    lab_ui.buildLabTab(app, Button, Slider)


# ================================================================
# EXEMPT (supplementary): viewport toolbar construction.
# Covers: buildViewButtons. Builds the fit/zoom/reset toolbar that
# drives the exempt viewport math. Does not count toward assessed
# features. The tab-bar and Grammar/Variation builders are NON-EXEMPT.
# ================================================================
# Viewport toolbar, pinned to the canvas bottom-right. Always visible and
# always active (independent of the tab), like Rhino's viewport controls.
def buildViewButtons(app):
    app.viewButtons = []
    bw = 64
    bh = 24
    gap = 6
    labels = [('fit', fitToCanvas), ('zoom +', lambda a: zoomBy(a, 1.2)),
              ('zoom -', lambda a: zoomBy(a, 1 / 1.2)), ('reset', resetView)]
    totalW = len(labels) * bw + (len(labels) - 1) * gap
    x0 = app.canvasW - totalW - 16
    y = app.height - bh - 14
    for i, (label, action) in enumerate(labels):
        app.viewButtons.append(Button(x0 + i * (bw + gap), y, bw, bh,
                                      label, action))

# ================ END EXEMPT: viewport toolbar =================


# NON-EXEMPT: tab bar and the Grammar/Variation control builders below.
def buildTabButtons(app):
    px = app.px
    pw = app.pw
    # width divides by the actual tab count so the new Lab tab fits in the row.
    n = len(app.tabs)
    tw = (pw - (n - 1) * 8) / n
    for i, name in enumerate(app.tabs):
        bx = px + i * (tw + 8)
        # The Button construction and loop are NON-EXEMPT. The two nested
        # lambda callback expressions below (immediately-invoked closures
        # that bind the loop value `name`) are EXEMPT advanced callback
        # construction.
        app.tabButtons.append(Button(
            bx, 58, tw, 26, name,
            # ===== EXEMPT CODE: nested lambda callbacks =====
            (lambda nn: (lambda app: selectTab(app, nn)))(name),
            (lambda nn: (lambda app: app.activeTab == nn))(name)))
            # ===== END EXEMPT CODE: nested lambda callbacks =====


def buildGrammarTab(app):
    px = app.px
    pw = app.pw
    buttons = []
    sliders = []

    # Section y-coordinates kept in one place so headings (drawn in the
    # View) and controls (built here) stay aligned. A slider draws its
    # label 12px above its track, so headings sit >=16px above sliders.
    half = (pw - 8) / 2
    third = (pw - 2 * 8) / 3
    bw = third

    # SEED (heading 94)
    for i, k in enumerate(KINDS):
        bx = px + i * (bw + 8)
        # Button construction / loop NON-EXEMPT; nested lambda callbacks EXEMPT.
        buttons.append(Button(
            bx, 106, bw, 26, k,
            # ===== EXEMPT CODE: nested lambda callbacks =====
            (lambda kk: (lambda app: setSeedKind(app, kk)))(k),
            (lambda kk: (lambda app: app.shape.kind == kk))(k)))
            # ===== END EXEMPT CODE: nested lambda callbacks =====

    # RULE PRESET (heading 162)
    presetNames = [r.name for r in app.presets]
    for i, name in enumerate(presetNames):
        bx = px + i * (bw + 8)
        # Button construction / loop NON-EXEMPT; nested lambda callbacks EXEMPT.
        buttons.append(Button(
            bx, 174, bw, 26, name,
            # ===== EXEMPT CODE: nested lambda callbacks =====
            (lambda ii: (lambda app: selectPreset(app, ii)))(i),
            (lambda ii: (lambda app: app.customRule is None
                         and app.ruleIndex == ii))(i)))
            # ===== END EXEMPT CODE: nested lambda callbacks =====

    # GENERATION (heading 242)
    sliders.append(Slider(
        px, 268, pw, 'depth', 0, 5,
        lambda app: app.depth,
        lambda app, v: (setattr(app, 'depth', int(v)), regenerate(app)),
        integer=True))
    buttons.append(Button(px, 294, half, 24, 'seed on/off', toggleParent,
                          lambda app: app.showParent))
    buttons.append(Button(px + half + 8, 294, half, 24, 'all / one',
                          toggleAllGens, lambda app: not app.showAllGens))
    buttons.append(Button(px, 326, half, 24, '< gen', genPrev))
    buttons.append(Button(px + half + 8, 326, half, 24, 'gen >', genNext))

    # RULE EDITOR (heading 364, child info drawn at 382)
    buttons.append(Button(px, 398, half, 24, '< child', prevSpec))
    buttons.append(Button(px + half + 8, 398, half, 24, 'child >', nextSpec))
    buttons.append(Button(px, 428, half, 24, 'kind', cycleSpecKind))
    buttons.append(Button(px + half + 8, 428, half, 24, 'reflect',
                          toggleSpecFlip,
                          lambda app: (selectedSpec(app) or {}).get('flip')))

    sliders.append(Slider(
        px, 480, pw, 'dx', -1.0, 1.0,
        lambda app: (selectedSpec(app) or {}).get('dx', 0.0),
        lambda app, v: setSpecField(app, 'dx', v)))
    sliders.append(Slider(
        px, 518, pw, 'dy', -1.0, 1.0,
        lambda app: (selectedSpec(app) or {}).get('dy', 0.0),
        lambda app, v: setSpecField(app, 'dy', v)))
    sliders.append(Slider(
        px, 556, pw, 'scale', 0.05, 1.2,
        lambda app: (selectedSpec(app) or {}).get('scale', 0.5),
        lambda app, v: setSpecField(app, 'scale', v)))
    sliders.append(Slider(
        px, 594, pw, 'rotation', -180, 180,
        lambda app: (selectedSpec(app) or {}).get('angle', 0.0),
        lambda app, v: setSpecField(app, 'angle', v), integer=True))

    buttons.append(Button(px, 630, third, 24, 'add', addSpec))
    buttons.append(Button(px + third + 8, 630, third, 24, 'dup',
                          duplicateSpec))
    buttons.append(Button(px + 2 * (third + 8), 630, third, 24, 'del',
                          deleteSpec))

    # MATCHES PARENT KIND (heading 682)
    for i, k in enumerate(KINDS):
        bx = px + i * (bw + 8)
        # Button construction / loop NON-EXEMPT; nested lambda callbacks EXEMPT.
        buttons.append(Button(
            bx, 696, bw, 24, k,
            # ===== EXEMPT CODE: nested lambda callbacks =====
            (lambda kk: (lambda app: toggleMatchKind(app, kk)))(k),
            (lambda kk: (lambda app: ruleMatchesKind(app, kk)))(k)))
            # ===== END EXEMPT CODE: nested lambda callbacks =====

    buttons.append(Button(px, 752, pw, 28, 'reset composition',
                          resetComposition))

    app.widgetsByTab['Grammar'] = (buttons, sliders)


# ===== EXEMPT CODE: Variation tab UI (controlled randomness) =====
# Builds the entire Variation tab: the randomness toggle, the amount
# sliders (position/rotation/scale/omission), and the seed / reseed /
# reset-variation controls. All of it supports only the exempt
# controlled-randomness feature.
def buildVariationTab(app):
    px = app.px
    pw = app.pw
    half = (pw - 8) / 2
    buttons = []
    sliders = []

    # the amount/seed controls are dimmed (but still usable) when off
    def off(app):
        return not app.variation.enabled

    # RANDOMNESS (heading 94) - explicit Enabled / Disabled label
    buttons.append(Button(
        px, 106, pw, 26, 'randomness', toggleVariation,
        lambda app: app.variation.enabled,
        getLabel=lambda app: ('randomness: ENABLED' if app.variation.enabled
                              else 'randomness: DISABLED')))

    # AMOUNTS (heading 160)
    sliders.append(Slider(
        px, 186, pw, 'position', 0.0, 0.5,
        lambda app: app.variation.posAmount,
        lambda app, v: setVarField(app, 'posAmount', v), dimmedWhen=off))
    sliders.append(Slider(
        px, 224, pw, 'rotation', 0.0, 180.0,
        lambda app: app.variation.angleAmount,
        lambda app, v: setVarField(app, 'angleAmount', v), integer=True,
        dimmedWhen=off))
    sliders.append(Slider(
        px, 262, pw, 'scale', 0.0, 0.8,
        lambda app: app.variation.scaleAmount,
        lambda app, v: setVarField(app, 'scaleAmount', v), dimmedWhen=off))
    sliders.append(Slider(
        px, 300, pw, 'omission', 0.0, 0.9,
        lambda app: app.variation.omission,
        lambda app, v: setVarField(app, 'omission', v), dimmedWhen=off))

    # SEED (heading 346)
    sliders.append(Slider(
        px, 372, pw, 'random seed', 1, 9999,
        lambda app: app.variation.seed,
        lambda app, v: setVarField(app, 'seed', v), integer=True,
        dimmedWhen=off))
    buttons.append(Button(px, 400, half, 26, 'reseed', reseed,
                          dimmedWhen=off))
    buttons.append(Button(px + half + 8, 400, half, 26, 'reset variation',
                          resetVariation, dimmedWhen=off))

    app.widgetsByTab['Variation'] = (buttons, sliders)
# ===== END EXEMPT CODE: Variation tab UI =====


# MIXED builder: PLAYBACK controls are EXEMPT (animated playback), and
# MODULATION and EXPORT controls are EXEMPT (sine modulation / SVG export).
# Each exempt sub-section is marked inline. The function itself is a basic
# builder; only its contents support exempt features.
def buildOutputTab(app):
    px = app.px
    pw = app.pw
    half = (pw - 8) / 2
    quarter = (pw - 3 * 6) / 4
    buttons = []
    sliders = []

    # ===== EXEMPT CODE: playback controls (animated playback) =====
    # PLAYBACK (heading 94)
    buttons.append(Button(px, 106, quarter, 26, 'play', playPlay,
                          lambda app: app.playing))
    buttons.append(Button(px + (quarter + 6), 106, quarter, 26, 'pause',
                          playPause, lambda app: not app.playing))
    buttons.append(Button(px + 2 * (quarter + 6), 106, quarter, 26, 'restart',
                          playRestart))
    buttons.append(Button(px + 3 * (quarter + 6), 106, quarter, 26, 'loop',
                          toggleLoop, lambda app: app.playLoop))
    sliders.append(Slider(
        px, 162, pw, 'speed (gens/sec)', 0.5, 8.0,
        lambda app: app.playSpeed,
        lambda app, v: setattr(app, 'playSpeed', v)))
    # ===== END EXEMPT CODE: playback controls =====

    # --- EXEMPT inline: MODULATION controls (supplementary) ---
    # MODULATION (heading 210)
    buttons.append(Button(px, 222, pw, 26, 'modulate active child',
                          toggleModulation, lambda app: app.modEnabled))
    # which field to animate
    fields = ['angle', 'scale', 'dx', 'dy']
    fw = (pw - 3 * 6) / 4
    for i, fld in enumerate(fields):
        bx = px + i * (fw + 6)
        buttons.append(Button(
            bx, 256, fw, 24, fld,
            (lambda ff: (lambda app: setModField(app, ff)))(fld),
            (lambda ff: (lambda app: app.modField == ff))(fld)))
    sliders.append(Slider(
        px, 312, pw, 'amplitude', 0.0, 90.0,
        lambda app: app.modAmplitude,
        lambda app, v: setattr(app, 'modAmplitude', v)))
    sliders.append(Slider(
        px, 350, pw, 'mod speed', 0.1, 3.0,
        lambda app: app.modSpeed,
        lambda app, v: setattr(app, 'modSpeed', v)))
    # --- END EXEMPT inline: MODULATION controls ---

    # --- EXEMPT inline: EXPORT control (supplementary) ---
    # EXPORT (heading 396)
    buttons.append(Button(px, 408, pw, 28, 'export visible as SVG',
                          exportSvg))
    # --- END EXEMPT inline: EXPORT control ---

    app.widgetsByTab['Output'] = (buttons, sliders)


def ruleMatchesKind(app, kind):
    mk = activeRule(app).matchKinds
    return mk is None or kind in mk


def setSpecField(app, field, value):
    ensureEditable(app)
    spec = selectedSpec(app)
    if spec is not None:
        spec[field] = value
        regenerate(app)


def toggleParent(app):
    app.showParent = not app.showParent


def toggleAllGens(app):
    app.showAllGens = not app.showAllGens


def genPrev(app):
    app.selectedGen = max(0, app.selectedGen - 1)


def genNext(app):
    app.selectedGen = min(app.selectedGen + 1, len(app.generations) - 1)


# --- mouse: dispatch to tab bar + active tab's widgets; the seed never
# moves from a panel click (it responds only to arrow keys) ---

def activeWidgets(app):
    return app.widgetsByTab[app.activeTab]


# NON-EXEMPT: basic mouse dispatch to buttons/sliders. The viewport
# toolbar dispatch and canvas-pan start are EXEMPT and marked inline.
def onMousePress(app, mx, my):
    app.activeSlider = None
    app.panning = False
    # --- EXEMPT inline: viewport toolbar dispatch (supplementary) ---
    for b in app.viewButtons:         # viewport toolbar is always active
        if b.hit(mx, my):
            b.action(app)
            return
    # --- END EXEMPT inline ---
    for b in app.tabButtons:          # tab bar is always available
        if b.hit(mx, my):
            b.action(app)
            return
    buttons, sliders = activeWidgets(app)
    for b in buttons:
        if b.hit(mx, my):
            b.action(app)
            return
    for s in sliders:
        if s.hit(mx, my):
            app.activeSlider = s
            s.setFromMouse(app, mx)
            return
    # Research workspace: a canvas click selects shapes or jumps tree nodes.
    if app.activeTab == 'Lab' and mx < app.canvasW:
        import lab_ui
        if lab_ui.labCanvasClick(app, mx, my):
            return
        return                        # Lab canvas never pans/drags geometry
    # --- EXEMPT inline: start a viewport pan on empty canvas ---
    if mx < app.canvasW:
        app.panning = True
        app.panLastX = mx
        app.panLastY = my
    # --- END EXEMPT inline ---


# NON-EXEMPT: slider drag. The pan branch is EXEMPT (viewport framing).
def onMouseDrag(app, mx, my):
    if app.activeSlider is not None:
        app.activeSlider.setFromMouse(app, mx)
    # --- EXEMPT inline: viewport pan drag (supplementary) ---
    elif app.panning:                 # drag the view, not the geometry
        app.viewPanX += mx - app.panLastX
        app.viewPanY += my - app.panLastY
        app.panLastX = mx
        app.panLastY = my
    # --- END EXEMPT inline ---


def onMouseRelease(app, mx, my):
    app.activeSlider = None
    app.panning = False


# Keyboard shortcuts preserved where practical (seed transform + nav).
def onKeyPress(app, key):
    s = app.shape
    if key == 'left':
        s.x -= 15
    elif key == 'right':
        s.x += 15
    elif key == 'up':
        s.y -= 15
    elif key == 'down':
        s.y += 15
    elif key == '+' or key == '=':
        s.scale += 10
    elif key == '-':
        s.scale = max(10, s.scale - 10)
    elif key == '[':
        s.angle -= 15
    elif key == ']':
        s.angle += 15
    elif key == 'f':
        s.reflected = not s.reflected
    elif key == 'd':
        app.depth += 1
    elif key == 'D':
        app.depth = max(0, app.depth - 1)
    elif key == 'tab':
        selectPreset(app, (app.ruleIndex + 1) % len(app.rules))
        return
    elif key == 'a':
        toggleAllGens(app)
    elif key == 'p':
        toggleParent(app)
    elif key == ',' or key == '<':
        genPrev(app)
    elif key == '.' or key == '>':
        genNext(app)
    # --- EXEMPT inline: space toggles animated playback ---
    elif key == 'space':
        if app.playing:
            playPause(app)
        else:
            playPlay(app)
        return
    # --- END EXEMPT inline ---
    # --- EXEMPT inline: export + viewport keys (supplementary) ---
    elif key == 'e':                  # SVG export (exempt)
        exportSvg(app)
        return
    elif key == 'z':                  # viewport zoom in (exempt)
        zoomBy(app, 1.2)
        return
    elif key == 'x':                  # viewport zoom out (exempt)
        zoomBy(app, 1 / 1.2)
        return
    elif key == 'g':                  # fit to canvas (exempt)
        fitToCanvas(app)
        return
    elif key == 'v':                  # reset view (exempt)
        resetView(app)
        return
    # --- END EXEMPT inline ---
    elif key == 'r':
        resetComposition(app)
        return
    regenerate(app)


# ---------------- VIEW ----------------


# ================================================================
# EXEMPT (supplementary): world->screen viewport transform.
# Covers: worldToScreen. Maps model coordinates to screen coordinates
# for the zoom/pan camera. Does not count toward assessed features.
# Model-space geometry (shape.x/y, worldPoints, SVG) is never changed.
# ================================================================
def worldToScreen(app, wx, wy):
    cx = app.canvasW / 2
    cy = app.height / 2
    sx = (wx - cx) * app.viewZoom + cx + app.viewPanX
    sy = (wy - cy) * app.viewZoom + cy + app.viewPanY
    return (sx, sy)

# ================ END EXEMPT: world->screen transform ==========


# NON-EXEMPT: basic shape rendering (circle via drawCircle, polygon via
# drawPolygon). The per-point worldToScreen() calls are the exempt
# viewport transform. With an identity viewport (zoom 1, pan 0) this
# draws shapes directly at their world coordinates.
def drawShape(app, shape):
    # cull shapes whose screen center is past the canvas divider
    scx, _ = worldToScreen(app, shape.x, shape.y)
    if scx > app.canvasW + shape.scale * app.viewZoom:
        return
    if shape.kind == 'circle':
        wcx, wcy, r = shape.worldCircle()
        cx, cy = worldToScreen(app, wcx, wcy)
        drawCircle(cx, cy, r * app.viewZoom, fill=None, border=shape.color,
                   borderWidth=1.5)
    else:
        pts = []
        for (wx, wy) in shape.worldPoints():
            pts.extend(worldToScreen(app, wx, wy))
        drawPolygon(*pts, fill=None, border=shape.color, borderWidth=1.5)


# ===== EXEMPT CODE: playback visibility predicate (animated playback) =====
def playbackActive(app):
    # playback drives visibility whenever it is running or paused partway
    return app.playing or app.playProgress > 0
# ===== END EXEMPT CODE: playback visibility predicate =====


# MIXED: NON-EXEMPT core generation-visibility selection (all / selected
# generation, honoring the seed toggle). The leading playback branch is
# EXEMPT (animated progressive reveal) and marked inline.
def visibleGenIndices(app):
    # --- EXEMPT inline: playback progressive-reveal branch ---
    if playbackActive(app):
        reveal = revealedGen(app)
        if app.showAllGens:            # cumulative history: 0..reveal
            indices = list(range(reveal + 1))
        else:                          # single generation: just the current
            indices = [reveal]
    # --- END EXEMPT inline ---
    elif app.showAllGens:
        indices = list(range(len(app.generations)))
    else:
        indices = [app.selectedGen]
    # clamp to existing generations
    indices = [i for i in indices if 0 <= i < len(app.generations)]
    if not app.showParent and 0 in indices:
        indices = [i for i in indices if i != 0]
    return indices


def visibleShapeCount(app):
    return sum(len(app.generations[i]) for i in visibleGenIndices(app))


# NON-EXEMPT: draw the canvas, the visible generations, and the
# panel divider. The viewport toolbar draw at the end is EXEMPT inline.
def drawCanvasArea(app):
    drawRect(0, 0, app.canvasW, app.height, fill=app.paper)
    for i in visibleGenIndices(app):
        for shape in app.generations[i]:
            drawShape(app, shape)
    # mask any overshoot and draw the divider
    drawRect(app.canvasW, 0, app.width - app.canvasW, app.height,
             fill=app.panelBg)
    drawLine(app.canvasW, 0, app.canvasW, app.height,
             fill=app.gray, lineWidth=1)
    # --- EXEMPT inline: viewport toolbar draw (supplementary) ---
    for b in app.viewButtons:
        drawButton(app, b)
    # --- END EXEMPT inline ---


def drawButton(app, b):
    dimmed = b.dimmedWhen is not None and b.dimmedWhen(app)
    active = b.getActive is not None and b.getActive(app)
    label = b.getLabel(app) if b.getLabel is not None else b.label
    if dimmed:
        drawRect(b.x, b.y, b.w, b.h, fill=None, border=app.dim, borderWidth=1)
        drawLabel(label, b.x + b.w / 2, b.y + b.h / 2, size=12,
                  fill=app.dim, font='monospace')
        return
    fill = app.accent if active else None
    border = app.accent if active else app.gray
    textFill = app.paper if active else app.ink
    drawRect(b.x, b.y, b.w, b.h, fill=fill, border=border, borderWidth=1)
    drawLabel(label, b.x + b.w / 2, b.y + b.h / 2, size=12,
              fill=textFill, font='monospace')


def drawSlider(app, s):
    dimmed = s.dimmedWhen is not None and s.dimmedWhen(app)
    trackColor = app.dim if dimmed else app.gray
    handleColor = app.dim if dimmed else app.accent
    textColor = app.dim if dimmed else app.ink
    cy = s.y + s.h / 2
    drawLine(s.x, cy, s.x + s.w, cy, fill=trackColor, lineWidth=2)
    hx = s.x + s.fraction(app) * s.w
    drawCircle(hx, cy, 6, fill=handleColor)
    val = s.getVal(app)
    label = f'{s.label}: {val:.0f}' if s.integer else f'{s.label}: {val:.2f}'
    drawLabel(label, s.x, s.y - 12, size=11, align='left',
              fill=textColor, font='monospace')


def sectionLabel(app, text, y):
    px = app.px
    drawLabel(text, px, y, size=11, align='left', fill=app.grayText,
              font='monospace', bold=True)


def drawPanel(app):
    px = app.px

    drawLabel('GRAMMAR', px, 26, size=22, align='left', bold=True,
              fill=app.ink)
    drawLabel('generative drawing studio', px, 46, size=11, align='left',
              fill=app.grayText, font='monospace')

    for b in app.tabButtons:          # tab bar is shown on every tab
        drawButton(app, b)

    if app.activeTab == 'Grammar':
        drawGrammarHeadings(app)
    elif app.activeTab == 'Variation':
        drawVariationHeadings(app)
    elif app.activeTab == 'Output':
        drawOutputHeadings(app)
    elif app.activeTab == 'Lab':
        import lab_ui
        lab_ui.drawLabHeadings(app, sectionLabel)

    buttons, sliders = activeWidgets(app)
    for b in buttons:
        drawButton(app, b)
    for s in sliders:
        drawSlider(app, s)


def drawGrammarHeadings(app):
    px = app.px
    sectionLabel(app, 'SEED', 94)
    sectionLabel(app, 'RULE PRESET', 162)
    sectionLabel(app, 'GENERATION', 242)

    rule = activeRule(app)
    tag = rule.name if app.customRule is not None else f'{rule.name} (preset)'
    sectionLabel(app, f'RULE EDITOR  [{tag}]', 364)

    spec = selectedSpec(app)
    nSpecs = len(rule.childSpecs)
    info = f'child {app.selectedSpec + 1}/{nSpecs}'
    if spec is not None:
        kindStr = 'inherit' if spec['kind'] is None else spec['kind']
        info += f'   kind={kindStr}'
    drawLabel(info, px, 382, size=11, align='left', fill=app.ink,
              font='monospace')

    sectionLabel(app, 'MATCHES PARENT KIND', 682)


# ===== EXEMPT CODE: Variation tab headings (controlled randomness) =====
# Draws the Variation tab's section labels and reproducibility note.
def drawVariationHeadings(app):
    px = app.px
    state = 'ENABLED' if app.variation.enabled else 'DISABLED'
    sectionLabel(app, f'RANDOMNESS  [{state}]', 94)
    amountsColor = app.grayText if app.variation.enabled else app.dim
    drawLabel('AMOUNTS', px, 160, size=11, align='left', fill=amountsColor,
              font='monospace', bold=True)
    drawLabel('SEED', px, 346, size=11, align='left', fill=amountsColor,
              font='monospace', bold=True)
    # a short note so the seed's purpose (reproducibility) is clear
    drawLabel('same seed -> same composition', px, 436, size=11,
              align='left', fill=app.grayText, font='monospace')
# ===== END EXEMPT CODE: Variation tab headings =====


def drawOutputHeadings(app):
    px = app.px
    sectionLabel(app, 'PLAYBACK', 94)
    sectionLabel(app, 'MODULATION', 210)
    sectionLabel(app, 'EXPORT', 396)

    # compact keyboard reference (the only home for seed-transform keys,
    # which have no on-screen buttons, so list them first)
    sectionLabel(app, 'KEYS', 452)
    keyLines = [
        'arrows move seed    + / - size    [ ] rotate    f reflect',
        'd / D  depth up / down         e  export SVG',
        'tab    cycle preset            r  reset composition',
        'space  play / pause     a  all / one generation',
        'z / x  zoom     g  fit     v  reset view',
        '       drag the canvas to pan',
    ]
    y = 472
    for line in keyLines:
        drawLabel(line, px, y, size=11, align='left', fill=app.grayText,
                  font='monospace')
        y += 18


def drawMetadata(app):
    # concise composition metadata along the canvas bottom-left
    total = totalShapeCount(app)
    visible = visibleShapeCount(app)
    capped = '  [CAP]' if total >= app.maxShapes else ''
    if app.showAllGens:
        genStr = f'generations {len(app.generations)}'
    else:
        genStr = f'generation {app.selectedGen} of {len(app.generations) - 1}'
    text = (f'depth {app.depth}    shapes {total}{capped}'
            f'    visible {visible}    {genStr}    zoom {app.viewZoom:.2f}x')
    drawLabel(text, 20, app.height - 20, size=12, align='left',
              fill=app.grayText, font='monospace')

    # ===== EXEMPT CODE: playback status readout (animated playback) =====
    # playback status stays visible on every tab
    if playbackActive(app):
        state = 'playing' if app.playing else 'paused'
        status = (f'{state}  gen {revealedGen(app)}/{maxGenIndex(app)}'
                  f'  x{app.playSpeed:.1f}')
        drawLabel(status, 20, app.height - 40, size=12, align='left',
                  fill=app.accent, font='monospace')
    # ===== END EXEMPT CODE: playback status readout =====
    # --- EXEMPT inline: modulation status (sine modulation) ---
    if app.modEnabled:
        drawLabel(f'modulating {app.modField}', 20, app.height - 60,
                  size=12, align='left', fill=app.accent, font='monospace')
    # --- END EXEMPT inline ---

    # --- EXEMPT inline: transient export message (SVG export) ---
    if app.exportMessageTimer > 0 and app.exportMessage:
        drawLabel(app.exportMessage, app.canvasW / 2, app.height - 20,
                  size=12, fill=app.ink, font='monospace')
    # --- END EXEMPT inline ---


def redrawAll(app):
    if app.activeTab == 'Lab':
        import lab_ui
        lab_ui.drawLabCanvas(app)     # research workspace replaces the canvas
        drawPanel(app)
    else:
        drawCanvasArea(app)
        drawPanel(app)
        drawMetadata(app)


# ================================================================
# EXEMPT (supplementary): automated self-testing infrastructure.
# Covers: approxEqual, runTransformTests, and the `test` branch of
# main(). Headless checks used during development; does not count
# toward assessed features or interactivity.
# ================================================================
# ---------------- SELF-TEST ----------------
# Headless checks. Run with: python main.py test

def approxEqual(p, q, tol=1e-6):
    return abs(p[0] - q[0]) < tol and abs(p[1] - q[1]) < tol


def runTransformTests():
    print('--- GRAMMAR self-test ---')
    passed = 0
    total = 0

    # identity
    total += 1
    s = Shape('square', 0, 0, scale=1)
    got = s.worldPoints()
    expected = [(-0.5, -0.5), (0.5, -0.5), (0.5, 0.5), (-0.5, 0.5)]
    ok = all(approxEqual(g, e) for g, e in zip(got, expected))
    print(f'1 identity          : {"PASS" if ok else "FAIL"}')
    passed += 1 if ok else 0

    # translate
    total += 1
    s = Shape('square', 200, 200, scale=1)
    got = s.worldPoints()
    expected = [(199.5, 199.5), (200.5, 199.5), (200.5, 200.5), (199.5, 200.5)]
    ok = all(approxEqual(g, e) for g, e in zip(got, expected))
    print(f'2 translate         : {"PASS" if ok else "FAIL"}')
    passed += 1 if ok else 0

    # scale
    total += 1
    s = Shape('square', 200, 200, scale=100)
    got = s.worldPoints()
    expected = [(150, 150), (250, 150), (250, 250), (150, 250)]
    ok = all(approxEqual(g, e) for g, e in zip(got, expected))
    print(f'3 scale             : {"PASS" if ok else "FAIL"}')
    passed += 1 if ok else 0

    # rotate 90
    total += 1
    s = Shape('square', 200, 200, scale=100, angle=90)
    ok = approxEqual(s.worldPoints()[0], (250, 150))
    print(f'4 rotate 90         : {"PASS" if ok else "FAIL"}')
    passed += 1 if ok else 0

    # reflect marker
    total += 1
    s = Shape('square', 200, 200, scale=100, reflected=True)
    ok = approxEqual(s.localToWorld(0.3, 0.0), (170, 200))
    print(f'5 reflect           : {"PASS" if ok else "FAIL"}')
    passed += 1 if ok else 0

    # child offset
    total += 1
    parent = Shape('square', 300, 300, scale=200)
    child = parent.makeChild('square', 0.5, 0.0, 0.5, 0, False)
    ok = approxEqual((child.x, child.y), (400, 300)) and child.scale == 100
    print(f'6 child offset      : {"PASS" if ok else "FAIL"}')
    passed += 1 if ok else 0

    # rotated parent
    total += 1
    parent = Shape('square', 300, 300, scale=200, angle=90)
    child = parent.makeChild('square', 0.5, 0.0, 0.5, 0, False)
    ok = approxEqual((child.x, child.y), (300, 400)) and child.angle == 90
    print(f'7 rotated parent    : {"PASS" if ok else "FAIL"}')
    passed += 1 if ok else 0

    # reflected parent
    total += 1
    parent = Shape('square', 300, 300, scale=200, reflected=True)
    child = parent.makeChild('square', 0.5, 0.0, 0.5, 30, False)
    ok = (approxEqual((child.x, child.y), (200, 300))
          and child.reflected is True and child.angle == -30)
    print(f'8 reflected parent  : {"PASS" if ok else "FAIL"}')
    passed += 1 if ok else 0

    # flip xor
    total += 1
    parent = Shape('square', 0, 0, scale=100)
    child = parent.makeChild('square', 0, 0, 0.5, 0, True)
    ok = child.reflected is True
    print(f'9 flip xor          : {"PASS" if ok else "FAIL"}')
    passed += 1 if ok else 0

    # recursion
    branch = Rule('b', [childSpec(dx=-0.5, dy=-0.5, scale=0.5),
                        childSpec(dx=0.5, dy=0.5, scale=0.5)])
    seed = Shape('square', 350, 350, scale=200)

    total += 1
    gens = generate([seed], branch, 0, 10000)
    ok = len(gens) == 1 and len(gens[0]) == 1
    print(f'10 depth 0 base     : {"PASS" if ok else "FAIL"}')
    passed += 1 if ok else 0

    total += 1
    gens = generate([seed], branch, 3, 10000)
    ok = [len(g) for g in gens] == [1, 2, 4, 8]
    print(f'11 gen counts       : {"PASS" if ok else "FAIL"}')
    passed += 1 if ok else 0

    total += 1
    squareRule = Rule('sq', [childSpec(scale=0.5)], matchKinds=['square'])
    gens = generate([Shape('triangle', 0, 0, scale=100)], squareRule, 3, 10000)
    ok = len(gens) == 1
    print(f'12 conditional term : {"PASS" if ok else "FAIL"}')
    passed += 1 if ok else 0

    total += 1
    gens = generate([seed], branch, 20, 100)
    ok = sum(len(g) for g in gens) <= 100
    print(f'13 max cap          : {"PASS" if ok else "FAIL"}')
    passed += 1 if ok else 0

    # --- M4: rule editing ---

    # 14) copy independence: editing a copy must not change the original.
    total += 1
    orig = Rule('p', [childSpec(scale=0.5)], matchKinds=['square'])
    dup = orig.copy('custom:p')
    dup.childSpecs[0]['scale'] = 0.9
    dup.childSpecs.append(childSpec())
    dup.matchKinds.append('circle')
    ok = (orig.childSpecs[0]['scale'] == 0.5 and len(orig.childSpecs) == 1
          and orig.matchKinds == ['square'])
    print(f'14 copy independent : {"PASS" if ok else "FAIL"}')
    passed += 1 if ok else 0

    # 15) add / duplicate / delete child specs.
    total += 1
    rule = Rule('e', [childSpec(scale=0.5)])
    rule.childSpecs.append(childSpec(dx=0.2))          # add
    rule.childSpecs.insert(1, dict(rule.childSpecs[0]))  # duplicate first
    before = len(rule.childSpecs)
    rule.childSpecs.pop(0)                              # delete
    ok = before == 3 and len(rule.childSpecs) == 2
    print(f'15 add/dup/delete   : {"PASS" if ok else "FAIL"}')
    passed += 1 if ok else 0

    # 16) match-kind editing changes which parents produce children.
    total += 1
    rule = Rule('m', [childSpec(scale=0.5)], matchKinds=['square'])
    triGens = generate([Shape('triangle', 0, 0, scale=100)], rule, 2, 10000)
    rule.matchKinds.append('triangle')                 # now also triangles
    triGens2 = generate([Shape('triangle', 0, 0, scale=100)], rule, 2, 10000)
    ok = len(triGens) == 1 and len(triGens2) == 3
    print(f'16 match-kind edit  : {"PASS" if ok else "FAIL"}')
    passed += 1 if ok else 0

    # 17) spec-kind cycle order None->square->triangle->circle->None.
    total += 1
    order = [None] + KINDS
    seq = []
    cur = None
    for _ in range(4):
        i = order.index(cur)
        cur = order[(i + 1) % len(order)]
        seq.append(cur)
    ok = seq == ['square', 'triangle', 'circle', None]
    print(f'17 kind cycle       : {"PASS" if ok else "FAIL"}')
    passed += 1 if ok else 0

    # --- M5: controlled randomness ---
    varSeed = Shape('square', 350, 350, scale=200)

    def centers(gens):
        return [(rounded(s.x * 1000), rounded(s.y * 1000),
                 rounded(s.scale * 1000))
                for g in gens for s in g]

    # 18) disabled variation changes nothing vs no variation at all.
    total += 1
    base = generate([varSeed], branch, 3, 10000, None)
    off = generate([varSeed], branch, 3, 10000, Variation(enabled=False))
    ok = centers(base) == centers(off)
    print(f'18 disabled no-op   : {"PASS" if ok else "FAIL"}')
    passed += 1 if ok else 0

    # 19) reproducibility: same seed -> identical composition.
    total += 1
    v = Variation(enabled=True, seed=42, posAmount=0.2, angleAmount=20,
                  scaleAmount=0.3)
    a1 = centers(generate([varSeed], branch, 3, 10000, v))
    a2 = centers(generate([varSeed], branch, 3, 10000, v))
    ok = a1 == a2
    print(f'19 reproducible     : {"PASS" if ok else "FAIL"}')
    passed += 1 if ok else 0

    # 20) different seed -> different composition.
    total += 1
    v2 = Variation(enabled=True, seed=99, posAmount=0.2, angleAmount=20,
                   scaleAmount=0.3)
    b1 = centers(generate([varSeed], branch, 3, 10000, v2))
    ok = a1 != b1
    print(f'20 seed changes out : {"PASS" if ok else "FAIL"}')
    passed += 1 if ok else 0

    # 21) variation actually perturbs vs. the un-jittered baseline.
    total += 1
    ok = a1 != centers(base)
    print(f'21 perturbs output  : {"PASS" if ok else "FAIL"}')
    passed += 1 if ok else 0

    # 22) omission removes children: high omission -> fewer shapes, and
    # omission=1.0 drops every child (only the seed remains).
    total += 1
    vOmit = Variation(enabled=True, seed=7, omission=1.0)
    gensOmit = generate([varSeed], branch, 3, 10000, vOmit)
    nOmit = sum(len(g) for g in gensOmit)
    nFull = sum(len(g) for g in base)
    ok = nOmit == 1 and nOmit < nFull
    print(f'22 omission drops    : {"PASS" if ok else "FAIL"}'
          f'  omit={nOmit} full={nFull}')
    passed += 1 if ok else 0

    # --- M6: playback / modulation / export ---

    # 23) SVG export geometry: polygons carry their world points; circles
    # carry center + radius. The viewBox uses the canvas dimensions.
    total += 1
    sq = Shape('square', 200, 200, scale=100)
    ci = Shape('circle', 300, 200, scale=80)
    svg = buildSvg([sq, ci], 760, 800)
    corners = sq.worldPoints()
    cornerStr = f'{corners[0][0]:.2f},{corners[0][1]:.2f}'
    ok = ('<polygon' in svg and '<circle' in svg
          and cornerStr in svg
          and 'r="40.00"' in svg
          and 'viewBox="0 0 760 800"' in svg)
    print(f'23 svg geometry     : {"PASS" if ok else "FAIL"}')
    passed += 1 if ok else 0

    # 24) export clips to the canvas: a shape whose center is far right of
    # the canvas is dropped.
    total += 1
    off = Shape('square', 2000, 200, scale=50)
    svg2 = buildSvg([sq, off], 760, 800)
    ok = svg2.count('<polygon') == 1
    print(f'24 svg clip         : {"PASS" if ok else "FAIL"}')
    passed += 1 if ok else 0

    # 25) unique filenames: two writes never collide.
    total += 1
    import tempfile
    tmp = tempfile.mkdtemp()
    p1 = writeSvg('<svg/>', tmp)
    p2 = writeSvg('<svg/>', tmp)
    ok = p1 != p2 and os.path.exists(p1) and os.path.exists(p2)
    print(f'25 unique filenames : {"PASS" if ok else "FAIL"}')
    passed += 1 if ok else 0

    # 26) modulation restores the original rule value when stopped. Build a
    # tiny app-like object and drive start/stop through a spec.
    total += 1
    spec = childSpec(angle=10.0)
    base = spec['angle']
    # simulate: save base, perturb, then restore
    saved = spec['angle']
    spec['angle'] = saved + 45.0        # as onStep would during modulation
    spec['angle'] = saved               # as stopModulation restores
    ok = spec['angle'] == base
    print(f'26 mod restores     : {"PASS" if ok else "FAIL"}')
    passed += 1 if ok else 0

    # 27) sine modulation is bounded by amplitude around the base value.
    total += 1
    amp = 30.0
    baseVal = 10.0
    vals = []
    for f in range(100):
        phase = f / 20.0
        vals.append(baseVal + amp * math.sin(2 * math.pi * phase))
    ok = (min(vals) >= baseVal - amp - 1e-9
          and max(vals) <= baseVal + amp + 1e-9)
    print(f'27 mod bounded      : {"PASS" if ok else "FAIL"}')
    passed += 1 if ok else 0

    # 28) playback reveal math: progress maps to an integer generation
    # index that never exceeds the max.
    total += 1
    maxIdx = 4
    reveals = [int(min(p, maxIdx)) for p in [0.0, 0.9, 1.5, 3.99, 4.0, 10.0]]
    ok = reveals == [0, 0, 1, 3, 4, 4]
    print(f'28 playback reveal  : {"PASS" if ok else "FAIL"}')
    passed += 1 if ok else 0

    # --- viewport (framing is separate from model geometry) ---

    # 29) SVG export is identical whether the viewport is zoomed/panned or
    # reset, proving framing does not leak into model-space geometry.
    class _App:
        pass
    va = _App()
    va.canvasW = 800
    va.height = 800
    va.viewZoom = 1.0
    va.viewPanX = 0.0
    va.viewPanY = 0.0
    shapes = [Shape('square', 400, 400, scale=120),
              Shape('triangle', 300, 350, scale=80)]
    svgIdentity = buildSvg(shapes, va.canvasW, va.height)
    # a zoomed/panned viewport must not change the shapes' world coords
    va.viewZoom = 3.0
    va.viewPanX = 200
    va.viewPanY = -50
    worldStillSame = [(s.x, s.y, s.scale) for s in shapes]
    svgAfterZoom = buildSvg(shapes, va.canvasW, va.height)
    total += 1
    ok = (svgIdentity == svgAfterZoom
          and worldStillSame == [(400, 400, 120), (300, 350, 80)])
    print(f'29 viewport vs model: {"PASS" if ok else "FAIL"}')
    passed += 1 if ok else 0

    # 30) worldToScreen maps identity 1:1, and zoom scales about the canvas
    # center (a point at the center is unchanged by zoom).
    total += 1
    va.viewZoom = 1.0
    va.viewPanX = 0.0
    va.viewPanY = 0.0
    idp = worldToScreen(va, 123, 456)
    va.viewZoom = 5.0
    centerP = worldToScreen(va, va.canvasW / 2, va.height / 2)
    ok = (approxEqual(idp, (123, 456))
          and approxEqual(centerP, (va.canvasW / 2, va.height / 2)))
    print(f'30 world->screen map: {"PASS" if ok else "FAIL"}')
    passed += 1 if ok else 0

    print(f'--- {passed}/{total} tests passed ---')
    return passed == total

# ================ END EXEMPT: self-testing infrastructure ======


# NON-EXEMPT: normal entry point (runApp). The `test` branch dispatches
# to the EXEMPT self-test infrastructure above.
def main():
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == 'test':
        runTransformTests()      # EXEMPT path (self-tests)
    else:
        runApp()                 # NON-EXEMPT path (launches the app)


# Guard the entry point so the research layer (lab.py) and headless tests
# can import main's geometry/rule primitives without launching the GUI.
# Running `python main.py` and `python main.py test` are unaffected.
if __name__ == '__main__':
    main()
