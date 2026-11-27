// Run by tests/test_air_trace.py: node tests/air_trace_check.js
const assert = require("node:assert");
const { pinchRatio, penPoint, toPage, pageBox, simplify, Tracer } = require("../scripts/air_trace_core.js");

// A hand as 21 landmarks: only the wrist (0), thumb tip (4), index knuckle (5) and index tip (8) matter.
function hand(thumb, index, size = 0.2) {
  const marks = Array.from({ length: 21 }, () => ({ x: 0, y: 0 }));
  marks[0] = { x: 0.5, y: 0.9 };
  marks[5] = { x: 0.5, y: 0.9 - size };
  marks[4] = thumb;
  marks[8] = index;
  return marks;
}

// The pinch is measured against the hand's size, so it reads the same near and far.
const near = pinchRatio(hand({ x: 0.4, y: 0.5 }, { x: 0.5, y: 0.5 }, 0.2));
const far = pinchRatio(hand({ x: 0.45, y: 0.5 }, { x: 0.5, y: 0.5 }, 0.1));
assert.ok(Math.abs(near - 0.5) < 1e-9 && Math.abs(far - 0.5) < 1e-9);
assert.deepStrictEqual(penPoint(hand({ x: 0.4, y: 0.5 }, { x: 0.6, y: 0.7 })), { x: 0.5, y: 0.6 });

// The page box has the page's shape inside a 16:9 frame, centred, and maps to millimetres with +y up.
const box = pageBox(16 / 9, 140 / 90, 0.7);
assert.ok(Math.abs((box.width * 16) / (box.height * 9) - 140 / 90) < 1e-9 && Math.abs(box.height - 0.7) < 1e-9);
assert.ok(Math.abs(box.left * 2 + box.width - 1) < 1e-9);
assert.deepStrictEqual(toPage({ x: box.left, y: box.top + box.height }, box, 140, 90), [0, 0]);
const topRight = toPage({ x: box.left + box.width, y: box.top }, box, 140, 90);
assert.ok(Math.abs(topRight[0] - 140) < 1e-9 && Math.abs(topRight[1] - 90) < 1e-9);
assert.deepStrictEqual(toPage({ x: 0, y: 0 }, box, 140, 90), [0, 90]); // outside the box: held at the edge

// Simplify keeps corners and drops points on a straight run.
const bent = [[0, 0], [5, 0.1], [10, 0], [10, 5], [10, 10]];
assert.deepStrictEqual(simplify(bent, 0.6), [[0, 0], [10, 0], [10, 10]]);

// Pinch to draw: down below 0.3, and it stays down until the pinch opens past 0.45.
const tracer = new Tracer({ smooth: 1 });
assert.strictEqual(tracer.move([10, 10], 0.6), false);
assert.strictEqual(tracer.move([10, 10], 0.25), true); // pen down here
assert.strictEqual(tracer.move([30, 10], 0.4), true); // between the two limits: still down
assert.strictEqual(tracer.move([30, 30], 0.4), true);
assert.strictEqual(tracer.move([30, 30], 0.5), false); // lifted
assert.strictEqual(tracer.move([60, 60], 0.4), false); // between the limits from above: still up
assert.deepStrictEqual(tracer.file(), [[[10, 10], [30, 10], [30, 30]]]);

// A twitch of a pinch is not a stroke, a held key draws whatever the pinch, and a lost hand ends the stroke.
tracer.move([60, 60], 0.2);
tracer.move([60.5, 60], 0.9);
assert.strictEqual(tracer.strokes.length, 1);
tracer.move([80, 20], 0.9, true);
tracer.move([100, 20], 0.9, true);
tracer.lost();
assert.deepStrictEqual(tracer.file()[1], [[80, 20], [100, 20]]);
tracer.undo();
assert.strictEqual(tracer.strokes.length, 1);

// Smoothing pulls each new position part of the way, so jitter shrinks.
const smooth = new Tracer({ smooth: 0.5 });
smooth.move([0, 0], 0.1);
smooth.move([10, 0], 0.1);
assert.deepStrictEqual(smooth.at, [5, 0]);
console.log("air trace ok");
