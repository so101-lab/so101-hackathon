A small robot arm drew with a {marker_width_mm} mm felt-tip marker. You see the goal that was typed in, the planned strokes rendered cleanly, and a photo of what the arm actually put on the paper.

1. In `failures`, list the physical failures you see when you compare the photo with the plan: ink gaps, blots where the pen paused, wobble, features too small for the marker to draw, and strokes that merged or went missing. Name only what you can see.

2. In `revised_prompt`, write the next goal. Start it with the subject words from the goal, unchanged (for "draw a cat face, front view", start with "cat face, front view"). Spend the remaining characters on what this arm can draw, learned from these failures. Keep normal spaces between words. Example: "cat face, front view, bold lines, no dots". The arm types it on a keyboard one key at a time, so keep it to at most {max_chars} characters, all lowercase, using only these characters: {typeable}
