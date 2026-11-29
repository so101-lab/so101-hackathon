# Real arm: the ink blob, the missing edges and the uneven pen pressure (29 Nov 2026)

Bench diagnosis of run `rsi/runs/20261129-160222` (`rsi run --backend real --paste --panels`, goal "draw a star"),
and what changed in `rsi/src/rsi/rua_arm.py`, `deadband.py` and `loop.py` as a result.

- Source before the change: `bb8c15f`. Arm: SO-101 `5B79081103`, station `hebbian-rua` 0.1.5, felt-tip pen taped in the gripper.
- Evidence: the station's controller trace `/tmp/traces/controller/controller-1795930112397872915-trace.jsonl`
  (50 Hz commanded and measured joints for the whole session, 466 MB, not stored here) and the run's camera frames.
  `rsi/scripts/trace_freezes.py` reproduces the trace numbers below.

## What the run looked like

Round 1 drew a whole star in 16 s. Rounds 2 and 3 each ended with "Action sequence timed out (pen pressure?)",
a round blob about 6 mm across on the star's left point, and the last two edges missing.

## Finding 1: the blob is a station freeze, not pen pressure

| | round 1 | round 2 | round 3 |
|---|---|---|---|
| moves completed before the hold | all 23 | 18 of 23 | 18 of 23 |
| commanded joints unchanged for | n/a | 26.9 s | 27.1 s |
| draw phase | 15.9 s | 40.3 s (client timeout) | 40.3 s (client timeout) |

During the hold the arm was not straining against the paper: its command did not change at all. The pen rested on
one spot for 27 s, the 40 s client timeout fired, and the rest of the stroke was dropped.

The freeze reproduces with the pen 3 mm above the paper, and with single move commands as well as action sequences:

| joint speed | moves | freezes |
|---|---|---|
| 0.5 rad/s (as in the run) | 79 | 3 |
| 0.09 rad/s | 122 | 0 |

During a freeze the station reports the arm `moving`, segment `waypoint_0`, command `pending`. In the station source
(`server-core/src/control_loop/trajectory.rs`, `corner_path.rs`) a move re-plans at a lower speed when a joint
measured above 0.1 rad/s trails its command, and a move counts as arrived only when its reference is within
1e-12 rad of the target. The reading that fits both the source and the speed dependence is that a re-planned move
can end a hair off its target and never count as arrived. This is not proven by a station-side trace of the
reference; the speed test is the supporting evidence.

Two consequences in the old code made it worse. Each timeout raised the pen 0.7 mm as if it were friction, and that
was written to `calibration/real.json`: after this run the page plane sat 1.4 mm higher than round 1 drew at.
Repeated, that is how a run ends up too light to ink. And the page with missing edges was fed to the geometry
fit, which learned a shear of -0.23 from it.

## Finding 2: the arm stops short of every target, by an amount that depends on direction

Command minus measured joint angle at the end of each move, pen in the air, 0.09 rad/s, 178 moves:

| joint | after travelling forward | after travelling backward |
|---|---|---|
| shoulder_pan | +9.9 ± 1.1 mrad | -9.9 ± 1.3 mrad |
| shoulder_lift | -4.7 ± 6.2 | -28.4 ± 5.0 |
| elbow_flex | -5.0 ± 3.7 | -34.4 ± 7.2 |
| wrist_flex | +2.5 ± 6.1 | -14.1 ± 3.4 |
| wrist_roll | +7.6 ± 1.7 | -7.1 ± 1.6 |

The servos hold with proportional gain only (P 16 or 32, I 0), so each joint rests where its error balances gear
friction and gravity. At the pen tip, from forward kinematics on the measured joints, tracing round 2's star:

| | before | with dead-band compensation |
|---|---|---|
| along the page, away from the base (y) | -9.4 to +0.6 mm | -4.5 ± 0.6 mm |
| height (z) | -6.9 to -2.7 mm | -5.1 ± 0.5 mm |

So the same drawing was pressed up to 4 mm harder on strokes going one way than the other, and a segment shorter
than the dead band barely moved the pen. The constant part (the sag) is left alone: the page plane and the camera
crop were both set with it present.

Limits: the tip numbers come from joint encoders, so flex in the taped pen mount is not in them. The dead-band table
was measured in the air; the values on paper in the run's trace were within a few mrad of it.

## Finding 3: the page plane was tilted

With the direction effect gone, two test lines showed what was left: solid at y = 3 mm (near the arm), thin and
broken at y = 65 mm. Lowering the `y_corner` height in `calibration/real.json` by 1.6 mm (0.8 mm at the far edge of
the drawing area) gave solid lines at y = 5, 50 and 62 mm. `real.json` is local and not in the repository.

## What changed

- Pen-down moves run at `rua.draw_joint_speed = 0.09` rad/s, under the station's re-plan threshold.
- Every move has a time budget (travel time plus 3 s). A move that outlasts it is stopped and sent again, so the
  stroke carries on from the same waypoint. A freeze no longer changes the pen height.
- Each joint's resting error is learned from the station's joint feedback (a short swing above the page before the
  first stroke, then every move) and each command leads by the direction-dependent half of it.
- The pen is raised only when the station reports the arm settled short of a pen-down target.
- A round with an abandoned stroke does not update the pen height or the geometry fit.
- `arm.json` in each round folder records jams, freezes, abandoned strokes and the learned dead band.
- `waypoint_spacing_mm` on the real arm went from 16 to 30: one stop per star edge in place of two.

## Checked on the arm, and not checked

Checked on the used sheet from the run: five test lines and an 18 mm star with 6 mm edges, 0 freezes, 0 jams, no
abandoned strokes; the 6 mm edges came out as a closed outline with an open centre, not a blob. One freeze-free
star in the air.

Not checked: a full three-round `rsi run` on a fresh sheet, typing on the real keyboard through the new move path,
and the camera touch probe (`rsi touch`) through the new move path. A star now takes about 22 s plus a 9 s warm-up
once per run, against 16 s before.
