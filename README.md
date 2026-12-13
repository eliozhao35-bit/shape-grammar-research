# GRAMMAR — a computational-design research instrument for shape derivation

GRAMMAR is an interactive shape-grammar studio extended into a research
instrument for studying **how human intervention in algorithmic shape
derivation changes the distribution of design agency between the designer and
the computational system**.

It began as a generative drawing tool: a seed shape plus recursively applied
production rules produce geometric compositions. This iteration adds a **Lab**
workspace that turns the tool from something that *makes drawings* into
something that *measures the effect of intervention* — by letting a derivation
be stepped, inspected, redirected by hand, branched into alternatives, and
compared across automatic, human-guided, and hybrid regimes.

## What it does

**Original studio (the Grammar / Variation / Output tabs)**
- Square, triangle, and circle seed geometry with an affine transform pipeline.
- Production rules that map a parent shape to child shapes, with conditional
  matching by parent kind.
- Recursive generation with adjustable depth and a shape-count cap.
- A live rule editor (relative position, scale, rotation, reflection, kind;
  add / duplicate / delete child specs).
- Seeded, reproducible controlled randomness; animated generation playback;
  sinusoidal parameter modulation; zoom/pan/fit viewport; SVG export.

**Research layer (the Lab tab)**
- **Incremental derivation.** Start from a seed, advance one generation at a
  time, pause, and inspect intermediate states.
- **Human intervention.** Select individual shapes on the canvas and apply a
  chosen rule to just those shapes, then resume automatic stepping.
  Unselected shapes are always carried forward unchanged — nothing is silently
  deleted or mutated.
- **Branching history.** Every step is recorded as a node with its geometric
  state, parent, depth, applied rule, targeted shapes, decision provenance
  (seed / algorithm / human), and RNG state. Returning to an earlier node and
  branching never mutates existing history; human and algorithmic transitions
  are shown in different colors.
- **Comparative research workspace.** Run the same seed, rule library, seed
  value, and constraints under three regimes — automatic, human-guided, and
  hybrid — and compare the resulting compositions and derivation trees side by
  side.
- **Instrumentation and export.** Generation depth, shape count, rule-
  application sequence, human vs. algorithm decision counts, intervention
  locations, branch count, and a transparent geometric difference metric
  between trajectories. Results export to JSON + CSV, with an SVG per
  composition. (By design there is no single numeric "agency score": the
  metrics document observable decisions and outcomes, they do not claim to
  quantify agency.)

## Requirements

- Python 3.
- [`cmu-graphics`](https://pypi.org/project/cmu-graphics/) (the only external
  dependency). Everything else is the Python standard library.

## Install and run

```bash
# optional but recommended
python3 -m venv .venv && source .venv/bin/activate

pip install -r requirements.txt
python main.py
```

The Grammar tab is shown first. Click the **Lab** tab to enter the research
workspace.

## Computational methodology

The research question concerns the *distribution of agency* between designer
and algorithm. To make that observable, the Lab runs the same starting
conditions — identical seed geometry, rule library, seed value, and shape cap
— under three regimes and records who decided what at each step:

- **Automatic.** The algorithm applies a rule to the whole frontier each step,
  following a documented, reproducible policy (`AutoPolicy` in `lab.py`):
  `fixed` applies one rule every step; `cycle` rotates through a rule list;
  `random` draws a rule from a seeded generator advanced in lock-step with the
  derivation, so a given seed reproduces the run exactly.
- **Human-guided.** At each step the user chooses the rule and the target
  shapes explicitly.
- **Hybrid.** Automatic stepping proceeds until the user intervenes on selected
  shapes, then hands control back to the algorithm.

Every transition is stored as an immutable node carrying its geometric state,
parent, depth, applied rule, targeted shapes, provenance (seed / algorithm /
human), and RNG state. Because nodes are never mutated after creation,
returning to an earlier state and branching produces an independent trajectory
whose history stays intact — which is what makes before/after comparison and
the geometric difference metric meaningful.

### Using the Lab

- **mode** toggles `explore` ⟷ `compare`.
- **Explore:** `step auto` advances one algorithmic generation. Click shapes
  on the canvas to select them; `rule` cycles the rule to apply;
  `sel eligible` selects every shape the current rule matches; `apply sel`
  applies it to your selection (a human step), `apply all` to the whole
  frontier. `to parent` or clicking a node in the derivation-tree strip
  returns to an earlier state; `branch` forks a new trajectory from there.
- **Compare:** `run 3 regimes` executes automatic, human-guided, and hybrid
  derivations from identical starting conditions and shows them side by side;
  `export JSON/CSV/SVG` writes everything to `exports/`.

## Tests

The research logic and the GUI integration are covered by headless test
suites — no window required.

```bash
python main.py test          # core generation + transform suite
python test_lab.py           # research engine: determinism, branch
                             # independence, targeted application, state
                             # restoration, reproducibility, export
python test_gui_smoke.py     # GUI integration with stubbed drawing
python test_gui_real.py      # GUI against the real cmu_graphics backend
```

All four suites should report all tests passing.

## Project layout

```
main.py             Core studio: geometry, rules, generation, UI, I/O.
lab.py              Research engine (pure, no GUI dependency): incremental
                    derivation, branching derivation tree, rule library,
                    metrics, JSON/CSV export.
lab_ui.py           Lab tab: research canvas, selection, comparison view,
                    and the wiring into the studio.
test_lab.py         Headless tests for lab.py.
test_gui_smoke.py   GUI integration tests with stubbed drawing.
test_gui_real.py    GUI tests against the real cmu_graphics backend.
requirements.txt    Runtime dependency.
```

## Notes on origin

GRAMMAR started as a course term project (an interactive shape-grammar drawing
tool) and was then substantially extended into the research instrument
described here: the incremental derivation engine, the branching derivation
history, and the comparative research workspace are the new contributions.
Portions of the codebase were developed with AI assistance.

## License

See [LICENSE](LICENSE).
