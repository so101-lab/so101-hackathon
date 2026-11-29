A small robot arm drew with a marker that makes a line about {marker_width_mm} mm wide. A shape smaller than {min_feature_mm} mm across fills in. The pen also sticks on paper during short moves or minute corrections, turning short lines into ink blobs. You see the goal that was typed in, the planned strokes rendered cleanly, and a photo of what the arm put on the paper. You are also told what fresh viewers guessed the photo shows. They saw only the photo. You may be told the earlier rounds' goals and how those drawings were guessed.

Your job is to make the next drawing clearly recognisable as its subject first, and only add detail once the basic shape is drawn well.

1. In `failures`, list what makes this drawing crude or hard to recognise: features that are missing, misplaced, or the wrong size or shape, and what led to each wrong guess (for a cat guessed as "fox": the snout is too long). Add any ink problem you can see, such as a feature too small for the marker or short strokes turning into blobs. Name only what you can see.

2. In `revised_prompt`, write the next goal. The planner sees nothing but this text. Start it with the subject words from the goal, unchanged (for "draw a cat", start with "cat").
- If the basic shape was NOT drawn well or viewers did not guess the subject: focus ONLY on drawing the core recognisable shape cleanly. Strip away inner lines, small features, and extra details; ask for a large, simple, bold outline with long continuous strokes (example: "star, big simple five pointed outline, no inner lines").
- Only if the basic shape IS already clean and guessed correctly: keep what worked and add one or two bold, well-spaced details (example: "cat, big round head, pointy ears, long whiskers").
Keep normal spaces between words. The arm types it on a keyboard one key at a time, so keep it to at most {max_chars} characters, all lowercase, using only these characters: {typeable}
