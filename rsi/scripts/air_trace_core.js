// The logic of air_trace.html with no browser in it, so Node can test it (tests/test_air_trace.py).
//
// A hand in front of a webcam becomes pen strokes: the point between the thumb tip and the index
// fingertip is the pen, and pinching them together puts the pen down. Strokes come out in drawing-area
// millimetres with +y up: the strokes file `rsi plot` draws.

const THUMB_TIP = 4, INDEX_KNUCKLE = 5, INDEX_TIP = 8, WRIST = 0;

function distance(a, b) {
  return Math.hypot(a.x - b.x, a.y - b.y);
}

// How far apart the thumb and index tips are, as a share of the hand's size. Small means pinched.
// Dividing by the hand's size makes it the same near the camera and far from it.
function pinchRatio(landmarks) {
  const hand = distance(landmarks[WRIST], landmarks[INDEX_KNUCKLE]) || 1e-6;
  return distance(landmarks[THUMB_TIP], landmarks[INDEX_TIP]) / hand;
}

// Where the pen is: midway between the two tips, so it does not jump when they close.
function penPoint(landmarks) {
  return {
    x: (landmarks[THUMB_TIP].x + landmarks[INDEX_TIP].x) / 2,
    y: (landmarks[THUMB_TIP].y + landmarks[INDEX_TIP].y) / 2,
  };
}

// A camera point (0..1 across the frame, already mirrored) as drawing-area millimetres, +y up.
// `box` is the part of the frame that stands for the page: {left, top, width, height} in 0..1.
function toPage(point, box, widthMm, heightMm) {
  const x = ((point.x - box.left) / box.width) * widthMm;
  const y = (1 - (point.y - box.top) / box.height) * heightMm;
  return [Math.min(Math.max(x, 0), widthMm), Math.min(Math.max(y, 0), heightMm)];
}

// The part of a frame with this aspect (width / height) that stands for the page: centred, with the
// page's own shape, taking `share` of the frame's width or height, whichever limits it.
function pageBox(frameAspect, pageAspect, share) {
  let width = share, height = (share * frameAspect) / pageAspect;
  if (height > share) {
    height = share;
    width = (share * pageAspect) / frameAspect;
  }
  return { left: (1 - width) / 2, top: (1 - height) / 2, width, height };
}

function length(stroke) {
  let total = 0;
  for (let i = 1; i < stroke.length; i++) total += Math.hypot(stroke[i][0] - stroke[i - 1][0], stroke[i][1] - stroke[i - 1][1]);
  return total;
}

// Ramer-Douglas-Peucker: drop points that sit within `tolerance` of the line through their neighbours.
function simplify(stroke, tolerance) {
  if (stroke.length < 3) return stroke.slice();
  const [ax, ay] = stroke[0], [bx, by] = stroke[stroke.length - 1];
  const span = Math.hypot(bx - ax, by - ay);
  let worst = 0, index = 0;
  for (let i = 1; i < stroke.length - 1; i++) {
    const [px, py] = stroke[i];
    const off = span ? Math.abs((bx - ax) * (ay - py) - (ax - px) * (by - ay)) / span : Math.hypot(px - ax, py - ay);
    if (off > worst) { worst = off; index = i; }
  }
  if (worst <= tolerance) return [stroke[0], stroke[stroke.length - 1]];
  return simplify(stroke.slice(0, index + 1), tolerance).slice(0, -1).concat(simplify(stroke.slice(index), tolerance));
}

// Turns a stream of pen positions into strokes.
//   down / up: pinch ratios. The pen goes down below `down` and lifts only above `up`, so a pinch
//   that hovers near one value does not chatter.
//   smooth: 0..1, the share of each new position that is kept (1 = no smoothing).
class Tracer {
  constructor(options = {}) {
    this.options = { down: 0.3, up: 0.45, smooth: 0.5, spacingMm: 1.0, toleranceMm: 0.6, shortestMm: 1.5, ...options };
    this.strokes = [];
    this.current = null;
    this.penDown = false;
    this.at = null;
  }

  // One frame: where the pen is on the page (mm), and how pinched the hand is. `held` forces the pen
  // down (a key or mouse button), whatever the pinch.
  move(pagePoint, pinch, held = false) {
    const { down, up, smooth, spacingMm } = this.options;
    this.at = this.at ? [this.at[0] + smooth * (pagePoint[0] - this.at[0]), this.at[1] + smooth * (pagePoint[1] - this.at[1])] : pagePoint.slice();
    const wasDown = this.penDown;
    this.penDown = held || (wasDown ? pinch < up : pinch < down);
    if (this.penDown && !wasDown) this.current = [this.at.slice()];
    else if (this.penDown) {
      const last = this.current[this.current.length - 1];
      if (Math.hypot(this.at[0] - last[0], this.at[1] - last[1]) >= spacingMm) this.current.push(this.at.slice());
    } else if (wasDown) this.lift();
    return this.penDown;
  }

  // The hand left the frame, or the pen lifted: finish the stroke.
  lift() {
    const { toleranceMm, shortestMm } = this.options;
    if (this.current && this.current.length >= 2 && length(this.current) >= shortestMm) {
      this.strokes.push(simplify(this.current, toleranceMm));
    }
    this.current = null;
    this.penDown = false;
  }

  lost() {
    this.lift();
    this.at = null;
  }

  undo() {
    if (this.current) this.current = null;
    else this.strokes.pop();
  }

  clear() {
    this.strokes = [];
    this.current = null;
  }

  // The strokes file: a list of strokes, each a list of [x, y] in millimetres, rounded to 0.1 mm.
  file() {
    return this.strokes.map((stroke) => stroke.map(([x, y]) => [Math.round(x * 10) / 10, Math.round(y * 10) / 10]));
  }
}

const core = { pinchRatio, penPoint, toPage, pageBox, simplify, length, Tracer };
if (typeof module !== "undefined") module.exports = core;
if (typeof window !== "undefined") window.airTrace = core;
