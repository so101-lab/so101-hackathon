# RSI loop: cheapest fixes on the mock, 2026-11-26

**Status:** completed, exploratory. Three runs per condition, all on the mock arm.
- Neuralwatt `deepseek-v4.1-flash` stood in for every model, because no Gemini key was available.
- Pages are renders with fake marker faults (`[fake_marker]`, seed 0), not photos of ink.
- Source: branch `rsi-scaffold` at `a18192d`. Condition C differs only in `critique_prompt_C.md`.
- Config: `config.toml`, the same for all nine runs.
- Data: `comparison.json` (per condition, per round, plus every run).
- Images: `side_by_side_<condition><repeat>.jpg`, and `conditions_run1.jpg` (the first repeat of A, B and C, top to bottom).

## Question

In the first full runs (`../2026-11-26-rsi-loop-analysis.md`), the loop learned the arm's constraints but the likeness score fell. The subject shrank to "cat", and the scorer checks a front-facing cat face. Do the cheapest fixes stop that loss?

## Conditions

All conditions used the same scorer: one fresh-context call that returns two scores, `likeness` and `line_quality`. The earlier runs scored a single number, so their scores can't be compared with these.

| Condition | Round 1 goal | Critic prompt |
|---|---|---|
| A, baseline | "draw a cat" | unchanged |
| B, fix 1 | "draw a cat face, front view" | unchanged |
| C, fixes 1 and 2 | "draw a cat face, front view" | starts the next goal with the goal's subject words, unchanged, and keeps spaces between words |

## Results

Mean of 3 runs per condition. "Subject kept" is the share of goals that still contain "face". One A goal, "...no face", matches that text while meaning the opposite.

| Condition | Round | Likeness | Line quality | Strokes | Blots | Subject kept |
|---|---|---|---|---|---|---|
| A | 1 | 5.3 | 2.7 | 9.3 | 25.7 | 0 |
| A | 2 | 4.3 | 3.3 | 6.7 | 19.3 | 0.33 |
| A | 3 | 3.3 | 2.3 | 6.0 | 17.0 | 0.67 |
| B | 1 | 7.0 | 3.3 | 8.3 | 26.0 | 1 |
| B | 2 | 5.7 | 3.0 | 5.3 | 28.3 | 1 |
| B | 3 | 5.7 | 3.0 | 7.0 | 24.0 | 1 |
| C | 1 | 6.7 | 3.3 | 9.3 | 28.0 | 1 |
| C | 2 | 6.0 | 3.0 | 9.0 | 34.7 | 1 |
| C | 3 | 6.3 | 3.0 | 9.3 | 24.0 | 1 |

Goals typed in round 3:
- **A:**
  - "cat,3 bold strokes,no pauses,no face"
  - "catface,bigsmoothlines,no-dots,no-pause"
  - "cat,5 straight lines,no dots,no pauses"
- **B:**
  - "cat face,5 bold lines,no tiny,no pauses"
  - "catface,bigshapes,2cmmin,nodots"
  - "cat face, 6 big strokes, no ink dots"
- **C:**
  - "cat face, front view, bold, big, no dots"
  - "cat face, front view, smooth bold lines"
  - "cat face, front view bold even, no blobs"

![First run of each condition: A, B, C, top to bottom](conditions_run1.jpg)

## What this shows

1. **Naming the scored subject in round 1 (fix 1) is the largest effect.**
   - Round 1 likeness rose from 5.3 (A) to about 7 (B and C).
   - Every B and C goal kept "cat face", while A's goals drifted to bodies, side views and, once, "no face".
   - That is the decision this test was for: the human's round 1 goal must name what the scorer checks.

2. **Keeping the subject words unchanged (fix 2) holds likeness across rounds.**
   - In C, all three runs typed "cat face, front view" in every round, with normal spacing. Likeness stayed between 6.0 and 6.7.
   - B dropped "front view" and sometimes the spaces ("catface,bigshapes,..."). It fell from 7.0 to 5.7.
   - With n = 3 and a 1–10 model score, a difference of about one point is suggestive, not established.
   - The prompt change costs nothing, and it makes the typed text readable on camera. I have made C's critic prompt the default in `rsi/prompts/critique.md`.

3. **Neither fix brings back the physical improvement.**
   - Line quality sat at about 3 in every condition and round.
   - Only A cut its blots (26 → 17), and it did so by dropping strokes and detail, which is what cost it likeness.
   - C kept about 9 strokes and about 24–35 blots. Its critic wrote constraints like "bold, no dots". Those name the symptom, not the cause. The blots come from pen stops at stroke ends and sharp corners, and ears and whiskers have plenty of both.
   - So with these fixes, the loop keeps the subject but no longer learns the arm's limits. In the first runs, it learned the limits but lost the subject. No condition did both.

## Next options

These are cheapest first, each testable with one more batch of 3 mock runs:

- **Ask the critic to link each failure to the plan feature that caused it.** For example, "blots at every sharp corner and whisker end". Then it can ask for that feature's opposite: rounded ears, whiskers joined into one stroke, fewer stroke ends. This adds no knowledge of the arm to the prompt. It asks the critic to reason from what it sees.
- **Raise `max_prompt_chars` from 40 to about 60,** so there is room for both the subject and two constraints. It costs about 60 s of typing per round on the sim.
- **Check the fault model against a real marker before tuning more.** `wobble_mm` alone may cap line quality near 3, whatever the plan. If a real felt-tip blots less at corners than this model, the trade-off seen here may not exist on paper.

## Limits

- Three runs per condition, a stand-in model, a single seed for the fault model, rendered faults instead of ink, and no arm motion.
- The scorer is the same model family as the planner and critic.
- Conditions A and B ran in parallel. C started a few seconds later, after the critic prompt was edited. Each run's `prompts/` copy shows the prompt it used.
