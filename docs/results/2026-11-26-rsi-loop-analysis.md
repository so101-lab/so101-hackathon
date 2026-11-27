# RSI loop: first full runs (mock and MuJoCo sim), 2026-11-26

**Status:** completed, exploratory. One run per condition. Neuralwatt `deepseek-v4.1-flash` stood in for both Gemini models, because no Gemini key was available. These results are not Gemini results.

**Source:** branch `rsi-scaffold`.
- The mock run used the code at `bd2eecb`.
- The sim run used `0cbaa3b`, which is `bd2eecb` plus a one-time retry of a failed approach move.

Each run's `config.toml` sits next to its `results.json`.

## What ran

Both runs used the same settings:
- three rounds
- `rsi run --provider openai`, with "draw a cat" piped in as the round 1 goal
- 140 × 90 mm drawing area, at most 10 strokes and at most 40 typed characters
- the scorer's reference image `rsi/reference/cat.png`, a front-facing cat face

The two runs differ like this:

| Run | Arm | Folder |
|---|---|---|
| Mock | `MockArm`: no motion; typing goes straight into the console | `2026-11-26-mock-neuralwatt/` |
| Sim | `RuaArm` on the MuJoCo SO-101 (vendored RUA 0.1.5): every stroke and keypress runs as a RUA action sequence; typing echoes into the console | `2026-11-26-sim-neuralwatt/` |

**The "photo" is a render, in both runs.** Neither backend can photograph ink. The page photo is the commanded strokes rendered with fake marker faults (`[fake_marker]`, seed 0):
- a 4 mm blot wherever the pen stops (stroke ends and corner stops)
- a dot in place of any stroke shorter than 8 mm
- 0.4 mm smoothed wobble

The faults are our model of a felt-tip, not a measurement of one.

## Results

| Run | Round | Goal the console received | Strokes | Blots (fault model) | Score |
|---|---|---|---|---|---|
| Mock | 1 | draw a cat | 10 | 35 | 6 |
| Mock | 2 | cat, 6 bold lines, 1cm min, no pauses | 6 | 17 | 5 |
| Mock | 3 | cat,5biglines,1cm,nopause,noblobs | 5 | 20 | 1 |
| Sim | 1 | draw a cat | 10 | 37 | 6 |
| Sim | 2 | cat, big lines, no dots or pauses | 7 | 20 | 3 |
| Sim | 3 | cat, 6 bold lines, 1cm min, no blots | 6 | 17 | 4 |

![Sim run, rounds 1-3](2026-11-26-sim-neuralwatt/side_by_side.jpg)

### Sim timing per round (seconds)

| Round | Plan | Draw | Critique | Score | Type next goal |
|---|---|---|---|---|---|
| 1 | 20.8 | 89.1 | 16.3 | 4.4 | 100.0 (33 keys + Enter) |
| 2 | 30.4 | 67.9 | 19.5 | 4.4 | 106.4 (36 keys + Enter) |
| 3 | 12.3 | 47.1 | 16.3 | 8.0 | (not typed) |

A round took about 4 minutes, with typing the largest part (about 3 s per key). Drawing took 7–9 s per stroke. That is much less than the 23 s per stroke from `time_arm.py`, whose test strokes were longer and had more corners.

## What this shows

1. **The loop learned what the arm can draw.**
   - Every rewritten prompt carried constraints taken from the critique: bold lines, nothing under 1 cm, no pauses, no blots.
   - The planner followed them. Strokes fell from 10 to 5–6 and simulated blots from about 36 to about 17–20, in both runs.
   - Every critique named failures that are really in the render: blots at ear tips and stroke ends, wobble, eyes merged into blobs.
   - So the physical half of the idea works end to end, including typing through the only input channel.

2. **The score went down, because the loop and the scorer optimise different things.**
   - The score dropped in both runs (6 → 5 → 1 and 6 → 3 → 4).
   - The scorer compares each drawing with a front-facing cat face. The critic never sees that reference, and the goal "draw a cat" doesn't ask for a face.
   - As the critic spent its 40 characters on arm constraints, the subject shrank to "cat". The planner then drew full-body cats, and the scorer marked them down for missing the face.
   - The mock run's round 3 shows the squeeze directly: the critic removed spaces to fit ("cat,5biglines,1cm,nopause,noblobs").
   - Both runs show the same pattern, so it's unlikely to be noise. Still, this is one run each, with one stand-in model.

3. **Fewer, plainer strokes are what this fault model rewards.** The fake marker penalises stops, so it pushes the loop away from detail, and detail is what the reference face needs. A real marker may not penalise detail as hard. That is something to measure on the real arm, not something to assume.

4. **Reliability:**
   - On a freshly started station, the first approach move after `enable` stopped short of its target in both full sim runs ("A command in the step did not reach its requested target", step 0). It succeeded on a replay and in the earlier timing runs.
   - `RuaArm` now retries a sequence once when step 0 fails. Step 0 is always an in-air move, so a retry can't ink anything twice. The retry passed both times.
   - The cause is unknown. If the real arm shows it too, a short wait after `enable` is the next thing to try.

## What it suggests for the demo

These are options, listed cheapest first. Each can be checked with the same mock run (about 2 minutes) before spending sim or arm time on it.

- **Make the round 1 goal name what the scorer checks.** For example, "draw a cat face, front view". Then the critic has a subject worth keeping.
- **Tell the critic to keep the subject words from the goal verbatim**, and to spend the remaining characters on arm constraints.
- **Score likeness and line quality separately**, both in fresh context, and show both on screen. "Line quality improves while likeness holds" is a more honest story than one number.
- **Raise `max_prompt_chars`.** Typing costs about 3 s per key, so each extra 10 characters costs about 30 s per round.

## Limits

- n = 1 per condition, with a stand-in model rather than Gemini, and rendered faults rather than ink.
- Model calls are stochastic, so another run can give different prompts and scores.
- The fault model's parameters were chosen, not fitted to a real marker.
- The sim checks only that the motion is reachable and how long it takes. It does not check drawing quality.
