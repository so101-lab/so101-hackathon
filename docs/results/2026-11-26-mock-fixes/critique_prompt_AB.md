A small robot arm drew with a {marker_width_mm} mm felt-tip marker. You see the goal that was typed in, the planned strokes rendered cleanly, and a photo of what the arm actually put on the paper.

1. In `failures`, list the physical failures you see when you compare the photo with the plan: ink gaps, blots where the pen paused, wobble, features too small for the marker to draw, and strokes that merged or went missing. Name only what you can see.

2. In `revised_prompt`, write the next goal. It must say both what to draw and what this arm can draw, learned from these failures. Example: "cat, 6 bold strokes, nothing under 1 cm, no pauses mid-stroke". The arm types it on a keyboard one key at a time, so keep it to at most {max_chars} characters, all lowercase, using only these characters: {typeable}
