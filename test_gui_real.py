"""
REAL-backend GUI regression test.

Unlike test_gui_smoke.py (which stubs the draw functions), this test uses the
ACTUAL cmu_graphics library with its MVC guards active, so it catches the
class of bug that the stub concealed: writing an app.* attribute during
redrawAll (raises MvcException), and any real draw-function API mismatch.

It does NOT open a window. It emulates the framework's redraw cycle by
toggling the real guard flags (app._app._isMvc / inRedrawAll) around each
redraw, exactly as cmu_graphics does internally, then drives the full
required interaction sequence.

Run:  python test_gui_real.py
Exit code 0 only if every draw and action succeeds.
"""

import sys
import traceback

import cmu_graphics
import cmu_graphics.cmu_graphics as _cgm
cmu_graphics.runApp = lambda *a, **k: None   # never open a window

# cmu_graphics' own full-app-state hash, used by its MVC checker. Reusing it
# makes this test detect the exact violations the live framework detects.
_appHash = _cgm.appHash

import runpy
sys.argv = ['main.py']
runpy.run_path('main.py', run_name='__main__')

import main as g
import lab_ui
from cmu_graphics import app as realapp


results = []


def record(name, ok, err=None):
    print(f'{"PASS" if ok else "FAIL"}  {name}')
    if err:
        traceback.print_exception(type(err), err, err.__traceback__)
    results.append(ok)


def redraw(name):
    # Faithful to cmu_graphics' redrawAllWrapper: it hashes the ENTIRE app
    # state before and after redrawAll and raises MvcException if they differ.
    # We run that SAME snapshot check here, so any mutation of app state during
    # rendering - including nested objects, lists, dicts, or cached values on
    # app.lab - fails this test. This is the check the old (inRedrawAll-only)
    # version missed, which let a live crash through while tests passed.
    realapp._app.inRedrawAll = True
    try:
        h1 = _appHash()
        g.redrawAll(realapp)
        h2 = _appHash()
        if h1 != h2:
            record('draw (read-only): ' + name, False,
                   AssertionError('app state changed during redrawAll '
                                  '(MVC violation: the view mutated the model)'))
        else:
            record('draw (read-only): ' + name, True)
    except Exception as e:
        record('draw: ' + name, False, e)
    finally:
        realapp._app.inRedrawAll = False


def action(name, fn):
    # Actions run OUTSIDE redrawAll (like real event handlers), so app writes
    # are permitted here.
    try:
        fn()
        record('action: ' + name, True)
    except Exception as e:
        record('action: ' + name, False, e)


def run():
    print('--- REAL-backend GUI test ---')
    g.onAppStart(realapp)
    realapp._app._isMvc = True

    # The live crash happened on the FIRST Lab render with app.lab still fresh.
    # Switch via the real tab button handler (outside redraw), then render.
    labBtn = next(b for b in realapp.tabButtons if b.label == 'Lab')
    action('click Lab tab', lambda: g.onMousePress(realapp, labBtn.x + 2, labBtn.y + 2))
    redraw('Lab first render')

    # 3 automatic steps
    for i in range(3):
        action(f'auto step {i+1}', lambda: lab_ui.actStepAuto(realapp))
    redraw('after 3 auto steps')

    # select + targeted apply
    action('select eligible', lambda: lab_ui.actSelectEligible(realapp))
    action('apply to selection', lambda: lab_ui.actApplyToSelection(realapp))
    redraw('after targeted apply')

    # return to a previous node + branch
    action('branch here', lambda: lab_ui.actBranchHere(realapp))
    action('apply to all (new branch)', lambda: lab_ui.actApplyToAll(realapp))
    redraw('after branch')

    # three-regime comparison + render + export
    action('run 3 regimes', lambda: lab_ui.actRunExperimentSuite(realapp))
    redraw('COMPARE render')
    action('export JSON/CSV/SVG', lambda: lab_ui.actExport(realapp))

    # back to Grammar (regression) + all three original tabs render
    grammarBtn = next(b for b in realapp.tabButtons if b.label == 'Grammar')
    action('click Grammar tab', lambda: g.onMousePress(realapp, grammarBtn.x + 2, grammarBtn.y + 2))
    for tab in ['Grammar', 'Variation', 'Output']:
        btn = next(b for b in realapp.tabButtons if b.label == tab)
        action('select ' + tab, lambda b=btn: g.onMousePress(realapp, b.x + 2, b.y + 2))
        redraw(tab + ' render')

    # onStep on the Lab tab
    labBtn = next(b for b in realapp.tabButtons if b.label == 'Lab')
    action('select Lab', lambda: g.onMousePress(realapp, labBtn.x + 2, labBtn.y + 2))
    action('onStep', lambda: g.onStep(realapp))

    passed = sum(1 for r in results if r)
    total = len(results)
    print(f'--- {passed}/{total} real-backend checks passed ---')
    return passed == total


if __name__ == '__main__':
    ok = run()
    # swallow cmu_graphics' atexit "add run()" banner noise on success path
    sys.exit(0 if ok else 1)
