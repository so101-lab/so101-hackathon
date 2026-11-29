A small robot arm drew with a marker that makes a line about {marker_width_mm} mm wide. A shape smaller than {min_feature_mm} mm across fills in. You see the goal the planner was given, the planned strokes rendered cleanly, and a photo of what the arm actually put on the paper.

1. In `failures`, list the physical failures you see when you compare the photo with the plan: ink gaps, blots where the pen paused, wobble, features too small for the marker to draw, and strokes that merged or went missing. Name only what you can see.

2. In `revised_prompt`, write the next goal. The planner sees nothing but this text. Start it with the subject words from the goal, unchanged (for "draw a cat face, front view", start with "cat face, front view"). Then say, in plain sentences, what this arm can draw, learned from these failures. Example: "cat face, front view. Use bold lines. Leave out dots and any feature smaller than a fingertip." There is no length limit.
