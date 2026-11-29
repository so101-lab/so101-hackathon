# RSI: the arm that prompts itself

An SO-101 that can't draw well gets better on its own. It draws. Gemini critiques the drawing and rewrites the prompt. Then the arm types that prompt on the same keyboard a human used to start it.

Models do the judging. Plain code does everything else.

Each round:

1. **Goal.** A human types the round 1 goal into the console. The arm types the goal for every later round.
2. **Plan.** `gemini-4-hydrogen` turns the goal into pen strokes in millimetres. It sees only the typed goal. With `--planner picture`, a picture model draws line art and code traces it.
3. **Tidy** (code). Strokes whose ends touch are joined, and the strokes are ordered to shorten travel in the air (`tidy.py`).
4. **Draw**, then **photograph** (code). The camera frame is cropped to the drawing area.
5. **Guess.** Three fresh `gemini-4-hydrogen` calls see only the page and say what it shows. Nothing tells them the goal.
6. **Critique.** `gemini-4-carbon` sees the goal, the plan, the page, those guesses, and the earlier rounds' goals and guesses. It lists what makes the drawing crude or hard to recognise, and writes the next prompt as art direction.
7. **Type** (code). The arm types the new prompt into the console, checking every key. That prompt becomes the next round's goal.

What to watch from round to round:

- **The guesses.** "bear, fox, dog" becoming "cat, cat, cat" needs no explaining. `--subject cat` also counts how many name it.
- **`ink_ratio`** (code): the ink on the page as a multiple of the ink the plan asked for. Blots and wobble raise it, and gaps lower it.
- **A reference score**, only with `--reference reference/cat.png`: a separate call scores likeness and line quality against that picture. It runs in the background while the arm types.

No Gemini model has run any of these prompts yet, and nothing has run on a real arm. Only fake and stand-in models have, in the tests and the sim. Each section below says what was checked.

## Commands at a glance

Run them from `rsi/` as `uv run rsi <command>`. Every command takes `--help`.

| Command | What it does | Needs |
|---|---|---|
| `run` | The loop: plan, draw, guess, critique, type the next goal | a model key; `--backend mock` needs no arm |
| `view` | The viewer screen: follows the newest run in a browser | nothing |
| `screen` | Round 1 only, for a list of subjects: which leave room to improve? | a model key |
| `guess` | What the blind guessers say about any pictures | a model key |
| `plot` | Draw a strokes file or the test card, with no model | nothing on the mock arm |
| `pen` | Show the pen in use, or measure one from a plotted test card | nothing |
| `picture` | Trace a picture, from the picture model or a file, into strokes | a model key, or a file |
| `refine` | Have the planner model redraw a hand sketch cleanly | a model key |
| `quickdraw` | Download Quick, Draw! doodles as strokes and pictures | internet |
| `teach`, `corners` | Teach the page and keys; mark the camera crop | the real arm |

`scripts/air_trace.html` is the page for drawing in the air.

## Pick a subject with room to improve

The loop shows improvement only when round 1 can be guessed wrong and a later round right. "draw a cat" may be named at once, which leaves nothing to show. Three things make a subject leave room:

- **It has look-alikes.** Viewers who miss it name the same neighbour (a zebra taken for a horse), so the critic has something exact to say.
- **A few features tell it apart,** and they can be drawn at the pen's size and said in a short typed prompt: stripes, a mane, a fin, a siren.
- **The planner leaves them out when given only the name.** Only a model run shows this.

```sh
uv run rsi screen                          # the candidates in reference/subjects.txt
uv run rsi screen zebra merlion --votes 5 --repeats 3
```

`screen` plans each subject once, renders the mock's page, and asks the guessers. It prints how many named it and what the rest took it for, least named first, and saves the pages. Look for subjects named by few and taken for the same thing each time. A subject named by none, with guesses all over the place, may be too hard for three rounds. Real ink is harder to read than the mock's page, and a fat pen harder still, so a subject that is borderline here leaves more room on paper.

More guessers give a steadier count: `loop.guess_votes = 5` shows "1 of 5, 3 of 5, 5 of 5" where three guessers can only show thirds.

Where to start, by reasoning alone:

| Subject | Likely taken for | What tells it apart |
|---|---|---|
| fox | dog, cat | pointed snout, bushy tail |
| shark | dolphin, fish | tall back fin, gill slits, teeth |
| zebra | horse | stripes |
| lion, tiger | cat | mane; stripes |
| ambulance | van | cross, roof light |
| merlion | lion, fish, mermaid | lion head on a fish tail, water from the mouth |
| durian, otter | pineapple or a spiky ball; dog or seal | thorns and a stem; whiskers and a thick tail |

- **Likely to leave no room:** cat and house, which viewers may name at once. They are in the list as the baseline.
- **Likely to stay wrong:** anything told apart by colour or fill, such as an orange, or a panda's black patches. Line art cannot show it, and filling an area costs many strokes.
- **Stroke cost:** a telling feature made of many strokes, such as a zebra's stripes, takes 7 to 19 s per stroke on the sim, and a fat pen needs the stripes well apart (`rsi pen` prints the spacing).
- **For the pitch:** choosing a subject because round 1 misses it is fair when round 1 is given only the subject's name and nothing holds the planner back. Say that this is how the subject was chosen.

Not run with a model yet: the candidate list and this table are reasoned, not measured.

## Setup (macOS Apple Silicon or Linux, Python 3.12)

```sh
cd rsi
uv sync                      # the mock backend and the tests
uv sync --extra rua          # adds the RUA SDK for the sim and real backends
cp .env.example .env         # then add GEMINI_API_KEY; .env is git-ignored
uv run pytest
```

## Run

```sh
uv run rsi run                              # mock arm: renders strokes, types into the console
uv run rsi run --backend rua-sim            # MuJoCo SO-101 and keyboard; start them first with ../scripts/up.sh
uv run rsi run --subject cat                # count how many of the blind guesses name the subject
uv run rsi run --backend real               # the real arm, after teaching (below)
uv run rsi run --backend real --paste       # fallback: paste each prompt instead of typing it
uv run rsi run --backend real --rounds 1 --type-first runs/<run>/round_3/next_prompt.txt   # stage version
uv run rsi run --backend real --resume runs/<run>   # carry on a run that stopped part-way
```

- **Resume:** rounds that reached their critique are kept. The first round that did not is redone on a fresh sheet, and its files move to `interrupted_round_N_1/`. A goal the console had already received is not typed again.
- **Model calls** time out after `models.timeout_seconds` and are made up to `models.attempts` times.

- **Round 1 goal:** type it into the terminal and press Enter.
- **No Gemini key:** `--provider openai` uses any OpenAI-compatible endpoint from `OPENAI_BASE_URL` and `OPENAI_API_KEY` (Neuralwatt in our runs), with the model names in `[models.openai]`.
- **Fake marker faults:** the mock and sim backends can't photograph ink, so their page "photo" is a render with faults added (`[fake_marker]` in `config.toml`). The pen blots wherever it stops, at stroke ends and corner stops. Strokes under 8 mm come out as dots, and lines wobble. Fewer, longer, smoother strokes therefore draw cleaner, which gives the critique something real to find. The faults are a model of a felt-tip, not a measurement of one.
- **Focus:** on the real backend, the terminal must have keyboard focus while the arm types.
- **Typeable text:** a single stylus nub can't hold Shift. So the critic may use only `typing.typeable` (lowercase letters, digits, space, comma and full stop by default), and the rewritten prompt is cut down to that set in code. A shorter set needs less of the keyboard in reach.
- **Checked typing:** after each press, the loop checks what the console received (`typing.check_keys`). A key that did not register is pressed again, and a wrong or doubled character is taken back with Backspace. If nothing arrives after four presses, or the line is still wrong after about three presses per character, the goal is pasted and the log says `paste after typing failed`. For this, the console reads the terminal one key at a time and echoes the keys itself.
- **Key repeat:** in the sim, each press holds the key down for about 0.65 s. Turn key repeat off on the machine the keyboard is plugged into, or a held key will type twice.
- **Subjects other than a cat:** type any goal. No reference picture is needed. Pass `--subject house` to count the guesses.
- **The RUA SDK version** in `pyproject.toml` (0.1.5) must match the station's version.
- **The real station:** start `rua serve` with the arm's profile and the overhead camera (`--camera overhead=<device>`). See RUA's `docs/hardware.md`. On connect, the RUA backend previews every drawing-area corner and every key, and stops before moving if any is out of reach.

## Teach the real arm

`uv run rsi teach` turns the torque off. Then hold the tool on each point when the terminal asks:

- **Page:** three corners of the page, with the marker tip.
- **Keys:** four corner keys (`typing.taught_keys`), with the stylus nub resting on each key without pressing it.

The positions go into `calibration/real.json`. Every other key is derived from a US layout, and the terminal prints the fit error.

- **Hold the tool pointing straight down while teaching.** The arm always draws and types pointing down, at the fixed jaw yaw `rua.jaw_yaw_degrees`. On a 5-joint SO-101, one orientation can't be held across the whole page. With the marker held along the jaw axis, its tip stays on that axis at any yaw.
- **Typing repeats the orientation you hold while teaching the keys.** The stylus nub sits off the jaw axis, so the nub, not the marker, has to lead onto the key. Hold it the same way on all four keys.
- **Reach is limited.** In the sim, a downward tool reaches a ring about 13 to 27 cm from the base axis, so the drawing area is 140 × 90 mm, not A4. The Keyboards section below has the layout that fits a page and a keyboard into it. `scripts/reach_map.py` prints the reachable grid for a given yaw and height. `scripts/time_arm.py` times one stroke and one typed phrase on either RUA backend.

## Drawing on the real arm

The real arm draws one joint move per waypoint (`point_to_point = true` under `[backends.real]`), so each move can be timed, retried and learned from. Three things in `rua_arm.py` and `deadband.py` keep the pen moving:

- **Slow with the pen down.** The station (0.1.5) re-plans a move when a joint trails its command, and a re-planned move can freeze part-way and never finish: the pen then rests in one spot and blots. It only re-plans for joints measured above 0.1 rad/s, so `rua.draw_joint_speed` stays at 0.09. Travel in the air keeps `rua.max_joint_speed`.
- **A watchdog on every move.** A move that outlasts its travel time by 3 s is stopped and sent again. The stroke carries on from the same waypoint, so no segment is lost. A freeze is not pen pressure and never changes the pen height.
- **Dead-band compensation.** The servos hold with proportional gain only, so each joint stops short of its command by an amount that depends on the way it last travelled. Uncompensated, the pen lags every target by 4 to 9 mm and rides 2 to 4 mm higher or lower with the stroke's direction. The arm swings each joint both ways above the page before its first stroke, learns each joint's resting error from the station's joint feedback, and leads every command by it. `rua.deadband_compensation = false` turns it off.

The pen height is raised only when the station reports that the arm settled short of a pen-down target (0.5 mm a time), and by the ink measure between rounds (`adapt.py`). A round with an abandoned stroke adapts nothing.

`scripts/trace_freezes.py` reads the station's controller trace and lists the holds and each joint's resting error.

## Keyboards

`typing.layout` names the keyboard (`keyboard.py`). The real key map and the sim keyboard are both built from it.

| Layout | Keys | Width at 19.05 mm pitch | For example |
|---|---|---|---|
| `ansi-60` | 61 | 286 mm | 60% boards |
| `ansi-75` | 84 | 305 mm | Logitech MX Mechanical Mini, Keychron K2 |
| `ansi-tkl` | 87 | 348 mm | tenkeyless boards |
| `ansi-full` | 104 | 429 mm | full-size boards |

All four share the same letter block, Enter, Backspace and space bar positions. The real key pitch and tilt come from the four taught keys, not from the layout.

### The keyboard in the sim

`../scripts/up.sh` starts `scripts/sim_with_keyboard.py` in place of RUA's example runner. It adds:

- **A keyboard** where `calibration/sim.json` says the keys were taught. Every key is a body on a spring. It registers when pushed past `sim_keyboard.actuation_mm`, and a neighbouring key registers if the aim is off. Key events go to the console over UDP.
- **A stylus nub** on the tool axis, 12 mm past the tool point. The gripper's fingers are 24 mm wide, wider than a key.
- **A white pad** under the drawing area. It is only there to be seen.

`scripts/place_sim_keyboard.py` writes the taught keys for a keyboard of a given pitch, height and place:

```sh
uv run scripts/place_sim_keyboard.py --azimuth -60 --radius 0.205 --pitch 19.05 --keytop 26   # MX Mechanical Mini
uv run scripts/place_sim_keyboard.py --pitch 18 --keytop 8                                    # a low laptop-style board
```

Travel, actuation point and press force are in `[sim_keyboard]`. The MX Mechanical values there (3.2 mm, 1.3 mm) are assumed, not measured.

**The sim layout** (straight-down tool, checked for reach on the MuJoCo arm):

- The keyboard is to the arm's right, its middle 205 mm from the base axis at 60 degrees right of straight ahead, facing a person opposite the arm.
- The drawing area is in front and to the left: x 0.12 to 0.21 m, y 0.03 to 0.17 m.
- Nothing solid can sit about 15 cm straight ahead of the base. The arm's rest pose lowers the gripper to the table there. Paper is fine.
- With the tool pointing straight down, the arm reaches a ring about 13 to 27 cm from the base axis, from its right side round to its front-left. A 31 cm keyboard and a 14 cm page fit only when they share that ring this way. This is the sim; check it on the real arm.

## The viewer screen

```sh
uv run rsi view            # then open http://127.0.0.1:8778 ; add ?big=1 to enlarge the type for filming
uv run rsi view --run runs/<run>     # show one run; the default follows the newest
```

A page for the screen beside the arm and for the video. Each round is a card: the goal and who typed it, the plan and the paper, what the strangers guessed (green when a guess names `--subject`), Gemini's critique, and the next prompt filling in key by key while the arm types it. `rsi plot` runs show as one card.

It is read-only: it reads the run's log folder about once a second and serves on this machine only. For it, each round writes `phase.txt` (what it is doing now) and the run writes `typing.txt` (the line as typed so far).

## The pen

A Sharpie, a fat whiteboard marker and a felt-tip draw lines of different widths, reach different lengths out of the gripper, and take different pressure. Name the pen, and the rest follows.

```sh
uv run rsi pen                                         # the pen in use, and the listed pens
uv run rsi run --backend real --pen whiteboard-bullet  # --pen also works on plot, corners and quickdraw
```

- **Listed pens** (`[pens.*]` in `config.toml`): `felt-tip`, `sharpie-fine`, `sharpie-ultra-fine`, `sharpie-chisel`, `whiteboard-bullet`, `whiteboard-chisel`. `pen.name` sets the default. The listed widths are nominal, not measured.
- **What follows from the line width** (`pen.py`):
  - the plan renders and the ink measure;
  - what the planner and the critic are told: the line width, the smallest shape that stays open (2 × line + 3 mm), and how close lines may run (line + 2 mm);
  - the clean-up joins strokes whose ends are closer than the line is wide;
  - the mock's blots scale with the line.
- **Any other pen, or the real width:** plot the test card, then measure it. Plain image code reads the line width off the page, left-to-right and upright, and says which of the 20, 10 and 5 mm circles kept an open middle.

  ```sh
  uv run rsi plot --test-card --backend real --pen felt-tip    # prints the measured width at the end
  uv run rsi pen --measure runs/<that run> --pen my-pen        # saves it to calibration/pen.json under that name
  uv run rsi run --backend real --pen my-pen
  ```

  The measurement needs the camera cropped to the page (`rsi corners`). At 3 pixels per mm it resolves about 0.3 mm. A width that differs by more than half between the two directions is reported as a chisel tip or a tilted pen.
- **Pen length:** the page is taught with the pen's tip, so teach the page again after changing the pen (three touches). Or set `pen.longer_mm` to how much further the new tip reaches.
- **Pressure:** `press_mm` drives the tip that far below the taught contact height. Keep 0 for a stiff tip in a stiff mount. A soft tip or a sprung holder can take about 1.
- **Colour:** the ink measure uses each pixel's darkest colour channel, so red, green and blue markers count as ink. A yellow or pale marker does not.
- Each run logs the pen as used in `pen.json`.

Checked on the mock arm and on clean renders at 0.8 to 5 mm. Not checked on a photo of real ink.

## Draw without a model, and test pictures

Three commands need no round of the loop. None of them has run on the real arm or with a Gemini model yet.

**`rsi plot`: the arm as a pen plotter.** It draws a strokes file through the same clean-up, camera crop and ink measure as a round, and logs to `runs/<timestamp>-plot-<name>/`.

```sh
uv run rsi plot --test-card --backend real                 # do this first on a new arm, marker or paper
uv run rsi plot reference/quickdraw/cat/01_recognised_<id>.json --backend real
uv run rsi plot runs/<run>/round_2/strokes.json --backend real --as-is    # draw a round's strokes again, as they were
```

- **A strokes file** is a JSON list of strokes. Each stroke is a list of `[x, y]` points in drawing-area millimetres, +y up. Every round writes one as `strokes.json`.
- **The test card** has lines of 40, 20, 10, 5 and 2 mm, circles of 20, 10 and 5 mm, a square and a zigzag for sharp corners, and a cross near each corner. One page shows the smallest feature this marker can draw, what a corner stop leaves, and how true the arm is across the page.
- `--as-is` skips the clean-up. `plot` has no stroke limit: at 7 to 19 s per stroke on the sim, count the strokes before you start.

**`rsi quickdraw`: real doodles to test with.** It downloads people's doodles from Google's Quick, Draw! dataset (345 words, CC BY 4.0) and fits each to the drawing area.

```sh
uv run rsi quickdraw cat house bicycle "hot air balloon"   # 6 recognised and 6 unrecognised doodles of each
uv run rsi quickdraw cat --skip 5000 --recognised 12 --unrecognised 0    # a different set
```

- Each doodle becomes a strokes file for `rsi plot` and a clean page picture, in `reference/quickdraw/<word>/`, with `sheet.jpg` to look through them and `index.json`.
- **Recognised** means Google's classifier named the doodle during the game. The unrecognised ones are real drawings that a viewer could not name: the same kind of page as a poor round 1.
- Only doodles with at most `loop.max_strokes` strokes are taken (`--max-strokes`). The download stops once it has enough, after about 1 MB.
- Credit the dataset wherever these drawings are shown: `index.json` holds the line to use.

**`rsi guess`: what do the guessers say?** It shows pictures to the blind guessers with no arm. Use it on the doodle pages, and on photos of ink.

```sh
uv run rsi guess reference/quickdraw/cat/*.jpg --subject cat --repeats 3
```

It prints each picture's first guesses, and with `--subject` how many name it. Two things to read from it: whether recognised doodles get named more often than unrecognised ones, and how much the guesses for one picture change between repeats.

## The picture planner

The first planner has a model write stroke coordinates. The second has a picture model draw line art, and plain code traces it: find the ink, thin every line to one pixel, walk the thinned lines into paths, simplify them, and keep the longest `loop.max_strokes`.

```sh
uv run rsi run --planner picture --subject cat        # the loop, with the picture model as the planner
uv run rsi picture "a cat"                            # one picture and its strokes, with no loop
uv run rsi picture --from my-drawing.png              # trace any picture file; no model
uv run rsi plot a-cat_strokes.json --backend real
```

- **In the loop** the typed goal is the picture model's prompt (`prompts/picture.md`). Each round logs `picture.png` and `trace.json` (paths found, strokes kept, millimetres of line left out), and the viewer shows the picture beside the paper.
- **The model** is `models.gemini.illustrator`. Its name is from Google's image docs and is not a Gemini 4 name: check at the briefing what is offered. The guesses and the critique stay on Gemini 4. The stand-in provider has no picture model.
- **Dots** (eyes, full stops) are kept as 1.5 mm strokes. Side branches shorter than 2 mm, which thinning leaves on thick lines, are dropped.
- **Strokes cost time:** 7 to 19 s each on the sim. A busy picture is cut to its longest strokes, and `trace.json` says how much was left out.

Checked: the trace on pictures drawn in code (lines, closed shapes, junctions, dots, white on black, transparent), and the loop with a fake picture model. Not checked: any call to a picture model, so the Gemini call and the prompt are untried.

## Draw in the air (to explore)

A person draws, the arm puts it on paper, and a model can redraw it more cleanly first. This sits beside the loop: it shares the clean-up, the pen and `rsi plot`, and nothing in the loop depends on it.

```sh
cd scripts && python3 -m http.server 8777        # then open http://localhost:8777/air_trace.html
uv run rsi plot ~/Downloads/trace.json --backend real
uv run rsi refine ~/Downloads/trace.json --note "a cat"    # writes trace_refined.json and a side-by-side picture
uv run rsi plot ~/Downloads/trace_refined.json --backend real
```

- **`scripts/air_trace.html`** shows the webcam with a box that stands for the page. The point between the thumb tip and the index fingertip is the pen. Pinch the two together to put the pen down, or hold Space. The mouse draws on the page picture too. Undo is Z, clear is C, and S saves `trace.json`, a strokes file in drawing-area millimetres.
- **Hand tracking** is MediaPipe's hand landmarker, in the browser. It loads from the internet. The page's first comment says how to save it beside the page for a room with poor Wi-Fi. With no hand tracking, the mouse still draws.
- **`rsi refine`** sends the sketch, as a picture and as strokes, to the planner model (`prompts/refine.md`). The prompt asks for the same drawing made clean, sized for the pen in use.
- `?width=140&height=90&pen=2` on the page's address set the drawing area and the line width shown.

Checked: the page's logic in Node; the page in headless Chrome with a fake camera, drawing with the mouse and saving. Not checked: hand tracking on a real camera (this workspace cannot load MediaPipe or see a hand), and `refine` with a real model.

## Crop the camera to the page

The overhead camera sees the keyboard, the arm and the table. The critic and the scorer should see only the drawing area, the same size as the plan render.

1. `uv run rsi corners --backend real` draws a tick at each corner of the drawing area and saves `calibration/camera_frame.jpg`.
2. Open `scripts/page_corners.html` in a browser and load that frame. Click the four tick corners in the order it asks for.
3. Save the JSON it shows as `calibration/camera.json`.

Do this again if the camera or the clipboard moves. Each round then logs the raw frame as `camera.jpg` and the crop as `page.jpg`. To try it without the arm, load any photo of a sheet into the page and click a rectangle's corners.

## Logs

Each run writes to `runs/<timestamp>/` (git-ignored). The run folder holds:

- a copy of `config.toml` and `prompts/`
- `side_by_side.jpg`
- `summary.json`

Each `round_N/` folder holds:

| File | What it holds |
|---|---|
| `goal.txt`, `input_mode.txt` | The goal as the console received it, and who entered it (`human`, `arm` or `paste`) |
| `plan_raw.json`, `strokes.json`, `plan.jpg` | The planner's output, the clipped strokes, and a render of the strokes |
| `strokes_planned.json`, `strokes.json` | The strokes as planned, and as drawn after the tidy step |
| `page.jpg`, `camera.jpg` | The page as the models see it, and the raw camera frame when the page was cropped from one |
| `ink.json`, `guess.json` | The ink on the page against the plan's; the blind guesses and how many name the subject |
| `critique.json`, `next_prompt.txt`, `score.json` | The raw critique, the prompt the arm types next, and the reference score if there is one |
| `timings.json` | Wall-clock start and end of each phase, for lining up with the phone footage |
| `arm.json` | Real arm only: pen jams, station freezes, abandoned strokes, the pen height, and each joint's learned resting error |

## Layout

| Path | What it does |
|---|---|
| `config.toml` | Model names, loop limits, drawing area, typing depths and backends |
| `prompts/` | The plan, guess, critique and score prompts. `critique_arm_limits.md` is the earlier critic (`loop.critic_prompt`) |
| `src/rsi/tidy.py` | Plotter-style clean-up of the planned strokes |
| `src/rsi/picture.py` | The picture planner: a picture traced into strokes in plain code |
| `src/rsi/view.py`, `scripts/viewer.html` | The viewer screen: a run as it happens, read from its log folder |
| `src/rsi/pen.py` | The pen in the gripper: listed pens, what follows from the line width, and measuring a pen from the test card |
| `src/rsi/plot.py`, `src/rsi/quickdraw.py` | Draw a strokes file with no model; the test card; Quick, Draw! doodles as strokes and pages |
| `src/rsi/keyboard.py` | Keyboard layouts |
| `scripts/sim_with_keyboard.py`, `scripts/place_sim_keyboard.py` | The MuJoCo sim with a keyboard in it; place a keyboard of a given size |
| `src/rsi/calibration.py` | Page frame from 3 corners; key positions from taught keys and the layout |
| `src/rsi/arm.py`, `src/rsi/rua_arm.py` | The arm interface; the mock backend; the RUA backend for both sim and real |
| `src/rsi/page.py` | The camera frame cropped to the drawing area; the ink measure |
| `scripts/page_corners.html` | Click the drawing area's corners on a camera frame |
| `src/rsi/console.py` | The console, the only route by which a goal reaches the loop |
| `src/rsi/loop.py` | The orchestrator and the round logs |
| `calibration/sim.json` | Taught points for the MuJoCo sim: the page corners and four keys of the sim keyboard |
| `reference/cat.png` | A reference picture for the optional score |
