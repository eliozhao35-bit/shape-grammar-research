"""
Headless smoke test for the GUI integration.

cmu_graphics draw calls are stubbed so we can drive the real event hooks
(onAppStart, selectTab, the Lab actions, onMousePress, redrawAll, onStep)
without opening a window. This catches integration errors in the Lab tab's
widget construction, canvas rendering, and mouse handling that the pure
lab.py tests cannot.

Run:  python test_gui_smoke.py
"""

import sys
import types

# --- stub cmu_graphics BEFORE importing main --------------------------
calls = {'draw': 0}


def _noop(*a, **k):
    calls['draw'] += 1


def _rgb(r, g, b):
    return ('rgb', r, g, b)


def _rounded(v):
    return int(round(v))


class _App:
    """Minimal stand-in for cmu_graphics' app object."""
    def __init__(self):
        self._mss = 30

    def setMaxShapeCount(self, n):
        self._maxShapes = n


fake = types.ModuleType('cmu_graphics')
for name in ['drawRect', 'drawLine', 'drawCircle', 'drawPolygon', 'drawLabel',
             'drawOval', 'drawArc', 'drawImage']:
    setattr(fake, name, _noop)
fake.rgb = _rgb
fake.rounded = _rounded
fake.gradient = lambda *a, **k: ('gradient', a)
fake.app = _App()


def _runApp(*a, **k):
    pass


fake.runApp = _runApp
sys.modules['cmu_graphics'] = fake

import main as g
import lab_ui


def make_app():
    app = _App()
    app.width = 1200
    app.height = 800
    # cmu_graphics would supply these; provide them for the headless harness.
    app.stepsPerSecond = 30
    g.onAppStart(app)
    return app


def check(name, fn):
    try:
        fn()
        print(f'PASS  {name}')
        return True
    except Exception as e:
        import traceback
        print(f'FAIL  {name}: {e}')
        traceback.print_exc()
        return False


def run():
    print('--- GUI smoke test ---')
    results = []

    app = make_app()

    # G1 app starts with the Lab tab registered and widgets built.
    def g1():
        assert 'Lab' in app.tabs
        assert 'Lab' in app.widgetsByTab
        buttons, sliders = app.widgetsByTab['Lab']
        assert len(buttons) > 0
    results.append(check('G1 Lab tab registered + widgets built', g1))

    # G2 original tabs still render without error.
    def g2():
        for tab in ['Grammar', 'Variation', 'Output']:
            g.selectTab(app, tab)
            g.redrawAll(app)
    results.append(check('G2 original tabs render', g2))

    # G3 Lab tab renders in EXPLORE mode.
    def g3():
        g.selectTab(app, 'Lab')
        g.redrawAll(app)
    results.append(check('G3 Lab EXPLORE renders', g3))

    # G4 stepping auto + applying to all works and advances the tree.
    def g4():
        L = lab_ui.ensureLab(app)
        n0 = len(L.derivation.nodes)
        lab_ui.actStepAuto(app)
        lab_ui.actApplyToAll(app)
        assert len(L.derivation.nodes) == n0 + 2
        g.redrawAll(app)
    results.append(check('G4 step auto + apply all', g4))

    # G5 shape selection via canvas click toggles selection.
    def g5():
        L = lab_ui.ensureLab(app)
        L.resetDerivation(app)
        lab_ui.actStepAuto(app)
        g.redrawAll(app)       # populates tree/positions + transform
        # click roughly at canvas center where geometry sits
        before = len(L.selection)
        g.onMousePress(app, (app.canvasW - lab_ui.TREE_W) / 2, app.height / 2)
        # may or may not hit; just assert no crash and selection is a set
        assert isinstance(L.selection, set)
    results.append(check('G5 canvas click handled', g5))

    # G6 select-eligible + apply-to-selection produces a human node.
    def g6():
        L = lab_ui.ensureLab(app)
        L.resetDerivation(app)
        lab_ui.actStepAuto(app)
        lab_ui.actSelectEligible(app)
        assert len(L.selection) > 0
        before = len(L.derivation.nodes)
        lab_ui.actApplyToSelection(app)
        assert len(L.derivation.nodes) == before + 1
        assert L.derivation.current.provenance == 'human'
    results.append(check('G6 select eligible + apply selection', g6))

    # G7 run-all-three-regimes populates COMPARE and renders.
    def g7():
        lab_ui.actRunExperimentSuite(app)
        L = lab_ui.ensureLab(app)
        assert set(L.runs.keys()) == {'automatic', 'human-guided', 'hybrid'}
        assert L.mode == 'COMPARE'
        g.redrawAll(app)
    results.append(check('G7 run 3 regimes + COMPARE renders', g7))

    # G8 export writes JSON/CSV/SVG files.
    def g8():
        import glob
        import os
        lab_ui.actExport(app)
        assert glob.glob(os.path.join('exports', 'experiment-*.json'))
        assert glob.glob(os.path.join('exports', 'experiment-*.csv'))
        assert glob.glob(os.path.join('exports', 'composition-*.svg'))
    results.append(check('G8 export JSON/CSV/SVG', g8))

    # G9 branch-here then apply creates a second leaf (independent branch).
    def g9():
        L = lab_ui.ensureLab(app)
        L.resetDerivation(app)
        lab_ui.actStepAuto(app)       # node A
        lab_ui.actStepAuto(app)       # node B (child of A)
        leaves_before = L.derivation.branchCount()
        lab_ui.actBranchHere(app)     # jump to A
        lab_ui.actApplyToAll(app)     # new child of A -> second leaf
        assert L.derivation.branchCount() == leaves_before + 1
    results.append(check('G9 branch creates independent leaf', g9))

    # G10 onStep runs without error on the Lab tab.
    def g10():
        g.selectTab(app, 'Lab')
        g.onStep(app)
    results.append(check('G10 onStep on Lab tab', g10))

    # G11 original key handling still works (regression).
    def g11():
        g.selectTab(app, 'Grammar')
        for k in ['d', 'D', 'tab', 'a', 'p', 'r']:
            g.onKeyPress(app, k)
        g.redrawAll(app)
    results.append(check('G11 original key handling', g11))

    passed = sum(1 for r in results if r)
    total = len(results)
    print(f'--- {passed}/{total} GUI smoke tests passed ---')
    return passed == total


if __name__ == '__main__':
    sys.exit(0 if run() else 1)
