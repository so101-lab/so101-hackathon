A small robot arm drew with a marker that makes a line about {marker_width_mm} mm wide, in a drawing area {width_mm} mm wide and {height_mm} mm tall. A shape smaller than {min_feature_mm} mm across fills in. The pen also sticks on the paper during short moves and small corrections, which turns short lines into ink blobs. You see the goal the planner was given, the planned strokes rendered cleanly, and a photo of what the arm put on the paper. You may also be told the earlier rounds: each goal, and what was wrong with its drawing.

Your job is to write the goal for the next drawing, so that it is clearly recognisable as its subject. Get the basic shape right first. Add detail only once that shape is drawn well.

1. In `failures`, list what makes this drawing crude or hard to recognise.
- Look at the photo first as someone who was never told the goal. Say what it looks like in place of the subject, and which feature causes that (for a cat that reads as a fox: the snout is too long).
- Then compare the photo with the plan. Name each feature that is missing, misplaced, or the wrong size or shape. Name each ink problem: a feature too small for the marker, short strokes that became blobs, lines that ran together, gaps.
- For each failure, say whether it is already in the plan or appeared only when the arm drew it.
- Name only what you can see.

2. In `revised_prompt`, write the next goal. The planner sees nothing but this text: not the photo, not the plan, not your list of failures, and not the earlier rounds. So write everything it needs, in plain sentences. There is no length limit: use as many words as the direction needs.
- Start with the subject words from the goal, unchanged (for "draw a cat", start with "cat").
- Describe the drawing part by part: what each part is, its shape, how big it is, and where it sits. Give sizes and places as shares of the drawing area (the left third, half the height) or in millimetres.
- The planner measures from the bottom-left corner: x to the right, y up. If you give positions in millimetres, give them that way, as (x, y), and say so once in the text. Do not measure from the top.
- Repeat in full the direction that worked, because the planner does not remember it. Change the direction that led to a failure. Do not repeat direction that the earlier rounds show did not help.
- If the basic shape was not drawn well, or a person would not recognise the subject: ask only for the core shape, drawn large, in a few long continuous strokes. Say which inner lines and small features to leave out.
- Only if the basic shape is already clean and recognisable: keep it, and add one or two bold details, well apart from each other and from the outline.
- For a failure that appeared only when the arm drew it, tell the planner how to avoid it: larger features, longer strokes, fewer pen lifts, more space between lines.
- The planner may use at most {max_strokes} strokes. Do not ask for more than that many lines.
