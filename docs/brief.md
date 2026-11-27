# RSI: the arm that prompts itself

Hackathon brief for team 1, Hebbian x Gemini Robotics and Physical AI Hackathon, Sun 29 Nov 2026, Lorong AI. Revision 3, 27 Nov 2026 (updated the same day for pens and the picked options). It replaces revision 2 (24 Nov). This is the repo's copy for the team. The first results and their review are in `docs/results/`.

**One-liner:** An SO-101 draws a picture nobody can name, and gets it recognised on its own. Fresh viewers guess what the page shows, Gemini turns the wrong guesses into art direction, and the arm types that direction on the same keyboard a human used to start it.

**Pitch line:** "Computer use agents let AI use a computer. Robot use agents let AI use a robot. We built a robot that uses the computer to rewrite its own prompt." Closing line: "RSI. Recursive self-improvement. Also: repetitive strain injury."

### What changed since revision 2

Decided by William on 26 Nov:

1. **The loop improves the drawing itself.** A crude drawing becomes a clearly recognisable one. Revision 2's focus, the arm learning what its body can draw, is now the older critic (`critique_arm_limits`).
2. **Models do the judging, code does the rest.** Gemini plans, guesses and critiques. Stroke clean-up, camera crop, ink measure, key positions and typing checks are plain code.
3. **Plotter-style stroke clean-up is in.** Strokes are joined and ordered before the arm draws them.
4. **Any subject, not only a cat.** No reference picture is needed.
5. **Keyboard:** probably the Logitech MX Mechanical Mini, with other sizes supported and a keyboard in the sim.

Found on the sim (26 Nov), and now part of the plan:

6. **The keyboard cannot sit straight ahead.** Keyboard to the arm's right, page front-left.
7. **The drawing area is 140 × 90 mm,** not A4.
8. **Rounds are longer than revision 2 estimated.** See the time budget.

Picked by William on 27 Nov, and built as first versions:

9. **Viewer screen** (`rsi view`).
10. **Picture planner:** a picture model draws line art and code traces it (`--planner picture`).
11. **Plot mode in the demo** (`rsi plot`).
12. **Air tracing,** as a thing to explore.
13. **Any pen:** a Sharpie, a fat whiteboard marker or another, named or measured.

Still open: see section 4.

**State of the evidence:** the loop of 26 Nov runs end to end on the mock arm and the MuJoCo arm, with stand-in models. The 27 Nov additions have run on the mock arm only. No Gemini model has run any prompt, and no picture model has been called. Hand tracking has not run on a real camera. Nothing has run on a real arm, a real marker or a real keyboard.

---

## 1. What makes this kind of demo work

- **The judges score four things:** innovation ("how did you work around the constraints?"), reliability ("does it actually work?"), X factor, and style ("did the room gasp?").
- **The submission, above all its 1-minute video, decides who pitches.** Submissions close at 17:00, a hard stop. The top 5 teams pitch at 18:00, with 3 minutes of pitch and 2 minutes of Q&A. Build what the video shows.
- **The improvement must be visible without explaining.** Three drawings side by side, each with what strangers said it was. "bear, fox, dog" becoming "cat, cat, cat" needs no caption. That sequence is the target, not a result: no run has produced it.
- **The improvement must be earned.** If round 1 is poor only because "draw a cat" is a short prompt, a judge will say Gemini could have drawn a good cat the first time. Each critique therefore reacts to something nobody knew in advance: what fresh viewers took the real ink for.
- **The model's role must be obvious.** A script cannot judge a drawing or direct the next one. A script can and does do everything else.
- **"Realistic" has a ceiling here.** A model that writes stroke coordinates gives line art: at best a detailed, clearly recognisable cat in 12 to 20 strokes. The picture planner gives better-looking line art within the same stroke count. Photo-like drawings need hundreds of strokes, which is hours at 7 to 19 s each.

## 2. What an expert would ask first

1. **Will the drawing visibly improve over 3 rounds?**
   - Not known. In the 9 mock runs with the earlier critic, neither score rose. The new guess and critique prompts have run only against fake models.
   - What carries the improvement is at most 60 typed characters of art direction per round, read by a planner that sees nothing else.
   - What can be learned before Sunday with no arm: `rsi guess` on Quick, Draw! doodles and on hand-drawn ink shows whether the guesses separate a good drawing from a poor one, and how much they change between repeats.
   - **The subject decides how much room there is.** If viewers name round 1 at once, nothing is left to show, and "draw a cat" may do exactly that. A subject leaves room when three things hold:
     - **It has look-alikes,** so viewers who miss it name the same neighbour and the critic has something exact to say: a zebra taken for a horse, a fox for a dog, a shark for a dolphin.
     - **A few features tell it apart,** drawable at the pen's size and sayable in a short typed prompt: stripes, a mane, a fin, a siren.
     - **The planner leaves them out when given only the name.** Only a model run shows this.
   - **Candidates** (`rsi/reference/subjects.txt`, reasoned and not yet measured): fox, raccoon, panda, tiger, lion; zebra, giraffe, cow, deer; shark, dolphin, penguin, owl, flamingo; violin, ambulance, fire engine, lighthouse, windmill; and for a Singapore room, merlion, durian and otter.
   - **Other levers on the same arc:** real ink and a fat pen make round 1 harder to read than any render, and that difficulty is earned on the page. Five guessers in place of three give a count that moves in fifths. A subject no viewer comes near in round 1 may not get there in three rounds.
   - `rsi screen` runs round 1 for a list of subjects with no arm, and prints how many viewers named each and what the rest took it for.
2. **Marker and typing nub on one gripper: which touches first?**
   - With the tool pointing straight down, whichever tip is lower touches the surface. A nub lower than the marker stops the marker reaching the paper. A marker lower than the nub puts ink on the keys.
   - The real backend handles this by typing in a tilted orientation taught by hand. In a quick sim test a tilted tool was not reachable off the centre line. The sim's nub sits on the tool axis with no marker modelled.
   - This is not settled, and it needs the real gripper. Options are in section 4.
3. **Does it fit the time?**
   - Sim timings: 2.7 s per key, 7 to 19 s per stroke. Two rounds with stand-in models took 401 s, with 131 s drawing 7 strokes and 134 s typing 50 keys per round.
   - At about 12 strokes and 45 characters, a round is roughly 4 to 7 minutes before Carbon's thinking time (11 s to 2 min per critique). Three rounds, with two typed prompts between them, are about 11 to 23 minutes. The real arm has not been timed.
   - The config defaults are 20 strokes and 60 characters, which is longer than that.
4. **Is the typing real?**
   - A human types the round 1 goal on the same keyboard. From then on the console's only input is what the arm types. The code checks every key as it lands, presses again or backspaces, and pastes only if typing fails.
   - The arm cannot hold Shift, so prompts use lowercase letters, digits, space, comma and full stop.
5. **Which Gemini 4 models?**
   - `gemini-4-hydrogen` plans and guesses (3 blind guesses in parallel). `gemini-4-carbon` critiques once per round.
   - The model names are as announced. Check them against the API at the 10:00 briefing, and ask whether the organisers provide keys.
6. **Is the entry valid?** The HQ page asks for RUA and "gemini 4", exactly four people per team, a team one-liner, one paragraph, a public 1-minute YouTube video and a GitHub link. Open items: five names are on team 1's list, and the repo is private.

**Prior art, so we pitch the right novelty:**
- **Typing robots:** Typinator (Brandeis, 2023, PincherX 100) found keys with OpenCV contours and learned which key was which by pressing each one and listening. Its team dropped letter recognition as unreliable. An Elephant Robotics arm typed poetry. NVIDIA's `so101-typing-task` is a trained policy for this arm.
- **Drawing robots with feedback:** FRIDA (Schaldenbrand, McCann and Oh, ICRA 2023) and CoFRIDA at CMU. Both are far beyond a one-day build.
- **LLMs refining their own prompts:** Self-Refine (Madaan et al., 2023) and OPRO (Yang et al., 2023).
- **What's new here:** the loop is closed physically, and the only way the robot can change its instructions is the interface a human uses. Pitch it as a fun, honest demonstration of robot use agents, not as a research claim.

## 3. The build

### The loop
1. **Goal.** A human types round 1, e.g. "draw a cat".
2. **Plan.** The typed goal becomes strokes in millimetres. Either Hydrogen writes the coordinates (`--planner strokes`, the default), or a picture model draws line art and code traces it (`--planner picture`).
3. **Tidy (code).** Join strokes whose ends touch, and order them to cut travel. Corner rounding exists but is off: on the sim it nearly doubled the drawing time.
4. **Draw, then photograph (code).** The camera frame is cropped to the drawing area.
5. **Guess (Hydrogen × 3).** Fresh viewers see only the page and say what it shows.
6. **Critique (Carbon).** It sees the goal, the plan, the page, the guesses and the earlier rounds. It writes the next prompt as art direction.
7. **Type (code).** The arm types that prompt, checking every key. It becomes the next goal.
8. **Repeat** for three rounds, then show the pages side by side with their guesses.

**What is shown each round:** the guesses, and how many name the subject (`--subject cat`). `ink_ratio` is a second, computed measure. A reference score is optional.

### Table layout (sim, straight-down tool)
- **Keyboard:** to the arm's right, its middle 205 mm from the base axis at 60 degrees right of straight ahead.
- **Page:** front-left, 140 × 90 mm drawing area.
- **Keep clear:** about 15 cm straight ahead of the base. The rest pose lowers the gripper to the table there.
- **Reach:** a ring about 13 to 27 cm from the base axis. Check all of this on the real arm first.

### Hardware
- **Pen:** any of a felt-tip, a Sharpie or a fat whiteboard marker. Name it with `--pen`, or measure it from the test card (`rsi pen --measure`). The line width then sets the renders, the prompts and the clean-up.
  - **Mount:** a foam sleeve or sprung holder, so small height errors do not press hard. Check that a fat marker's barrel fits the jaws.
  - **After a pen change:** teach the page again (three touches), or set `pen.longer_mm`.
  - **Chisel tips** draw a wider line one way than the other. The test card measurement reports it.
  - **Sharpie ink** goes through paper: put a backing sheet under the page. Whiteboard markers dry out uncapped.
- **Typing tip:** a rubber stylus nub or eraser nub. Where it mounts depends on question 2.
- **Keyboard:** MX Mechanical Mini (`ansi-75`, 84 keys), taped down, paired with the Mac that runs RUA by its Logi Bolt receiver. It is wireless only: the USB-C port charges and carries no keys. Turn key repeat off: each press holds the key about 0.65 s in the sim. Its travel and actuation values in the config are assumed, not measured.
- **Key positions:** teach four corner keys by hand; code derives the rest from the layout.
- **Paper:** on a clipboard, taught by three corners.
- **Cameras:** an overhead USB webcam for the page, and a phone on a tripod for the video. The event provides only the arm.
- **Machines:** the Mac runs RUA, the console and the arm. The Aftershock is the backup. Bring Ethernet, a power strip and an extension cord.

### Tools beside the loop (new, 27 Nov)
- `rsi view`: the viewer screen. A card per round with the goal, the plan, the paper, the guesses, the critique and the next prompt as the arm types it. It only reads the run's log folder.
- `rsi plot --test-card`: lines, circles, corners and corner crosses on one page. It shows what this arm and marker can draw before any model is involved.
- `rsi plot <strokes.json>`: the arm draws any strokes file, such as a Quick, Draw! doodle or an earlier round.
- `rsi quickdraw <words>`: real doodles, recognised and unrecognised, as strokes and as pictures.
- `rsi guess <pictures>`: the blind guessers on any pictures, with repeats.
- `rsi screen [subjects]`: round 1 only, with no arm, to find subjects that leave room to improve.
- `rsi pen`: the pen in use; `rsi pen --measure <test-card run>` reads a pen's line width off the page.
- `rsi picture "a cat"` and `rsi picture --from FILE`: one picture traced into strokes, from the picture model or from any picture file.
- `scripts/air_trace.html` and `rsi refine`: draw in the air or with the mouse, and have the planner model redraw the sketch cleanly (to explore).

### Team of four, in parallel
1. **Arm:** station and calibration, teaching, test card, tool mount, timing.
2. **Agent:** Gemini keys and model names, the prompts, the console, reading the guesses and critiques as they come.
3. **Props:** marker holder, typing tip, keyboard and paper fixtures, camera mount, lighting.
4. **Story:** films every round from the first closed loop, edits the video, writes the submission texts and the README, rehearses the stage version.

### Day plan (hacking 10:30 to 17:00)
| Time | Work |
|---|---|
| 10:30–11:30 | RUA quickstart on the organisers' arm; overhead camera; teach page and keys; settle the tool mount |
| 11:30–12:15 | `rsi plot --test-card`; camera crop (`rsi corners`); time one stroke and one phrase |
| 12:15–13:00 | Type one sentence on the real keyboard; first Gemini calls on a real page photo |
| 13:00–13:30 | Lunch |
| 13:30–14:30 | First closed rounds: plan, draw, guess, critique, type, redraw. Film everything |
| 14:30–16:00 | Full three-round takes, on more than one subject if time allows |
| 16:00–17:00 | Cut the 1-minute video, upload as public on YouTube, push the repo, submit |

### Stage version (3-minute pitch)
- **0:00–1:00:** play the 1-minute video.
- **1:00–2:30:** live, the arm types the prompt Carbon wrote after the last recorded round, then starts drawing (`--rounds 1 --type-first`).
- **2:30–3:00:** the afternoon's drawings side by side with their guesses, and the closing line.
- **Q&A:** the arm keeps drawing. `--paste` is the fallback if typing fails on stage.
- **Plot mode:** `rsi plot runs/<best run>/round_3/strokes.json` draws the best round again with no model call. It also draws a traced picture or an air-traced sketch.
- **Screen:** the viewer (`rsi view`, `?big=1`) beside the arm, in the video and on stage.

### 1-minute video storyboard
- **0–5 s:** "This robot can't draw. Watch it teach itself."
- **5–20 s:** A human types the goal ("draw a cat" here; the real subject comes from the screen). Round 1, sped up. The strangers' guesses appear on the page.
- **20–35 s:** Carbon's art direction appears, and the arm types it (4× speed), with the caption "RSI".
- **35–50 s:** Rounds 2 and 3, with the guesses changing.
- **50–60 s:** The three drawings side by side. "Recursive self-improvement. Also: repetitive strain injury."

The storyboard follows what the takes show. If the guesses do not converge, the side-by-side still shows what changed.

## 4. Options

Picked on 27 Nov and built as first versions: the viewer screen, the picture planner, plot mode in the demo, and air tracing. Still open: finding the keyboard, and the tool mount, which needs the team and a real gripper.

| Option | What it adds | What it costs or risks |
|---|---|---|
| **Viewer screen (picked).** A read-only page that shows the goal, plan, page photo, guesses, critique and the prompt being typed | Makes Gemini's role visible in the video and on stage | A few hours. It only reads the run folder, so it does not touch the loop |
| **Picture planner (picked).** Gemini makes a line-art picture and code traces it into strokes | Better-looking drawings than stroke coordinates from text | No picture model has been called yet. The model named in the config is not a Gemini 4 name. Round 1 may already be recognisable, which leaves the guesses less room to change |
| **Plot mode in the demo (picked).** The arm draws a known file with no model | A reliable drawing on stage. The tool exists (`rsi plot`) | Shows nothing Gemini does |
| **Air tracing (picked, to explore).** A person draws in the air, the arm draws it, Gemini refines it | Audience takes part; a strong stage moment | A new input pipeline (hand tracking). A second demo sharing the same hours on the day |
| **Finding the keyboard.** By camera contours, or by pressing keys and listening | No hand teaching; any keyboard | Camera-to-keytop calibration does not exist yet. Pressing-to-find needs no camera, and costs about 2.7 s per probe press |
| **Tool mount.** Tilted typing, nub on the moving jaw, a cover on the keys, or a human tool swap | Settles question 2 | Each needs the real gripper to try |

## 5. Before Sunday, with no arm

- **Gemini key:** run `rsi run` on the mock arm once with Gemini, then once with `--planner picture`, with `rsi view` open. This is the first time any prompt meets the real models.
- **Subject:** `rsi screen --votes 5 --repeats 3` on the candidate list, with each planner. Pick two or three subjects that few viewers name and that are taken for the same thing each time.
- **Guess check:** `rsi quickdraw cat house bicycle`, then `rsi guess ... --subject cat --repeats 3`. Do the same with photos of hand-drawn ink from the event marker.
- **Keyboard:** measure the MX Mechanical Mini's key travel, turn key repeat off, and check that the console reads keys one at a time in the Mac's terminal (tested through a pseudo-terminal only).
- **Tool mount:** tape the marker and a nub to anything gripper-shaped and look at which touches first.
- **Air tracing:** open `scripts/air_trace.html` on the Mac and try the pinch with a real hand. Save MediaPipe beside the page for the venue's Wi-Fi.
- **Entry:** settle the four names, and make the repo public. The work is on `main` (27 Nov).
- **Pack:** the checklist is "Things to bring" in the repo's `README.md`: pens of each kind, paper and a backing sheet, the keyboard with its receiver, typing nubs, mount materials, the overhead webcam and a lamp, a phone tripod, the machines and their cables.
- **Discord:** ask about Carbon and Hydrogen API access, and whether the briefing adds interface rules.

## Sources

- Hackathon HQ: https://hebbianrobotics.com/hackathon/hq/ ; Luma: https://luma.com/1u8sl5mg
- RUA SDK: https://github.com/Hebbian-Robotics/rua
- Repo: `so101-lab/so101-hackathon`, branch `main`; `docs/sessions/2026-11-26.md` for the sim figures; `rsi/README.md` for every command
- Gemini 4 Hydrogen for robotics: https://developers.googleblog.com/gemini-hydrogen-for-robotics/
- Gemini 4 latency: https://aireiter.com/blog/gemini-4-carbon-vs-hydrogen-api-guide ; https://modelgrep.com/models/google/gemini-4-carbon
- Typinator: https://campus-rover.gitbook.io/lab-notebook/fiiva/reports/2023/typinator
- NVIDIA so101-typing-task: https://github.com/NVIDIA/so101-typing-task
- Elephant Robotics typing arm: https://www.hackster.io/Elephant-Robotics-Official/i-built-a-robot-arm-that-types-poetry-automatically-ee7053
- FRIDA: Schaldenbrand, McCann and Oh, ICRA 2023 ; CoFRIDA: https://www.cs.cmu.edu/news/2024/cofrida
- Self-Refine: Madaan et al., 2023 ; OPRO: Yang et al., 2023
- Quick, Draw! dataset (CC BY 4.0): https://github.com/googlecreativelab/quickdraw-dataset
- vpype (stroke clean-up ideas): https://github.com/abey79/vpype
- Robot use agents (Phillip Isola, Sep 2026): https://web.mit.edu/phillipi/www/writing/robot-use-agents.html
