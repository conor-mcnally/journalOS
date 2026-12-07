// Variables used by Scriptable.
// These must be at the very top of the file. Do not edit.
// icon-color: yellow; icon-glyph: magic;
// Journal OS - Mood Grid (v5)
// Scriptable script — the full Yale Mood Meter (100 words) as one big map of
// bubbles, laid out like the real chart: red (high energy, unpleasant) top
// left, yellow top right, blue bottom left, green bottom right, most intense
// words in the corners. Same words, colours and output as v4; what's new:
//   - the map is bigger than the screen: drag to pan it (with a little momentum)
//   - the bubble at the centre of the screen is the selected one: it swells,
//     its neighbours shrink and ease aside; when the map stops it settles so the
//     nearest bubble sits exactly in the centre
//   - tap a bubble to glide it to the centre
//   - the background takes the colour of the quadrant you're in
//   - tap the centre bubble to choose it; "‹ Change" goes back
// Selection is captured via document.title (read with evaluateJavaScript after
// the sheet closes) instead of intercepting navigation requests — this avoids
// Scriptable's "configured web view" restriction.
// Returns {"mood": "word"} (or "" if skipped) to the calling Shortcut.
// Shown full screen (present(true)), and the page itself is locked against
// bouncing, so dragging can't pull the view down.
//
// Run it from Shortcuts with Scriptable's "Run Script" action and
// "Open When Run" ON: a web view can't be shown inside Shortcuts, so Scriptable
// has to open. Script.setShortcutOutput() still hands the result back. Don't
// reopen Shortcuts from here (e.g. Safari.open("shortcuts://")): that resets
// Shortcuts to its home screen and kills the running shortcut.
//
// NOTE: the page's own script (inside fullHTML) must not use backticks or
// dollar-brace, because the whole page is one template string here.

const BUILD = "v5";  // shown small under the title; bump it on every change

const quadrants = {
  red: {
    hue: 355, label: "High energy, Unpleasant",
    grid: [
      ["Enraged", "Panicked", "Stressed", "Jittery", "Shocked"],
      ["Livid", "Furious", "Frustrated", "Tense", "Stunned"],
      ["Fuming", "Frightened", "Angry", "Nervous", "Restless"],
      ["Anxious", "Apprehensive", "Worried", "Irritated", "Annoyed"],
      ["Repulsed", "Troubled", "Concerned", "Uneasy", "Peeved"]
    ]
  },
  yellow: {
    hue: 45, label: "High energy, Pleasant",
    grid: [
      ["Surprised", "Upbeat", "Festive", "Exhilarated", "Ecstatic"],
      ["Hyper", "Cheerful", "Motivated", "Inspired", "Elated"],
      ["Energized", "Lively", "Enthusiastic", "Optimistic", "Excited"],
      ["Pleased", "Happy", "Focused", "Proud", "Thrilled"],
      ["Pleasant", "Joyful", "Hopeful", "Playful", "Blissful"]
    ]
  },
  green: {
    hue: 150, label: "Low energy, Pleasant",
    grid: [
      ["At ease", "Easygoing", "Content", "Loving", "Fulfilled"],
      ["Calm", "Secure", "Satisfied", "Grateful", "Touched"],
      ["Relaxed", "Chill", "Restful", "Blessed", "Balanced"],
      ["Mellow", "Thoughtful", "Peaceful", "Comfy", "Carefree"],
      ["Sleepy", "Complacent", "Tranquil", "Cozy", "Serene"]
    ]
  },
  blue: {
    hue: 215, label: "Low energy, Unpleasant",
    grid: [
      ["Disgusted", "Glum", "Disappointed", "Down", "Apathetic"],
      ["Pessimistic", "Morose", "Discouraged", "Sad", "Bored"],
      ["Alienated", "Miserable", "Lonely", "Disheartened", "Tired"],
      ["Despondent", "Depressed", "Sullen", "Exhausted", "Fatigued"],
      ["Despair", "Hopeless", "Desolate", "Spent", "Drained"]
    ]
  }
};

function panelColor(hue) { return `hsl(${hue}, 60%, 44%)`; }
function wordColor(hue, t) { return `hsl(${hue}, ${45 + t * 40}%, ${80 - t * 40}%)`; }
function textColorFor(t) { return t > 0.55 ? "white" : "rgba(0,0,0,0.75)"; }

// distance-from-quadrant-center-point, normalized 0 (mild) -> 1 (extreme corner of the chart)
function intensity(key, row, col) {
  if (key === "red") return (8 - row - col) / 8;
  if (key === "yellow") return ((4 - row) + col) / 8;
  if (key === "blue") return (row + (4 - col)) / 8;
  return (row + col) / 8; // green
}

// Where each quadrant sits on the 10x10 map (in 5x5 blocks).
const placement = { red: [0, 0], yellow: [0, 1], blue: [1, 0], green: [1, 1] };

const words = [];
for (const key of Object.keys(quadrants)) {
  const q = quadrants[key];
  const [qr, qc] = placement[key];
  for (let row = 0; row < 5; row++) {
    for (let col = 0; col < 5; col++) {
      const t = intensity(key, row, col);
      words.push({ word: q.grid[row][col], row: qr * 5 + row, col: qc * 5 + col, quad: key,
                   bg: wordColor(q.hue, t), fg: textColorFor(t) });
    }
  }
}
const quadInfo = {};
for (const key of Object.keys(quadrants)) {
  quadInfo[key] = { label: quadrants[key].label.replace(", ", " · "), panel: panelColor(quadrants[key].hue) };
}

const fullHTML = `
<html><head><meta name="viewport" content="width=device-width, initial-scale=1, user-scalable=no">
<style>
  * { -webkit-tap-highlight-color: transparent; box-sizing: border-box; margin:0;
      -webkit-user-select:none; user-select:none; -webkit-touch-callout:none; }
  html, body { height:100%; overflow:hidden; font-family:-apple-system, sans-serif; background:#000;
    overscroll-behavior:none; }
  body { position:fixed; inset:0; touch-action:none; }  /* no rubber-band bounce when dragging */
  .screen { position:absolute; inset:0; opacity:0; pointer-events:none; transition:opacity 0.25s ease; }
  .screen.active { opacity:1; pointer-events:auto; }

  #map { position:absolute; inset:0; overflow:hidden; touch-action:none; transition:background-color 0.5s ease;
    z-index:0; }  /* own layer: however big a bubble gets, it stays under the text and buttons */
  .bubble { position:absolute; left:0; top:0; border-radius:50%; display:flex; align-items:center;
    justify-content:center; text-align:center; font-weight:600; line-height:1; padding:0;
    white-space:nowrap; box-shadow:0 2px 8px rgba(0,0,0,0.18); will-change:transform; overflow:hidden; }
  .bubble.selected { box-shadow:0 0 0 3px white, 0 4px 14px rgba(0,0,0,0.3); }

  /* soft shade behind the text at the top and the button at the bottom */
  .shade { position:absolute; left:0; right:0; pointer-events:none; z-index:20; }
  #shade-top { top:0; height:110px; background:linear-gradient(rgba(0,0,0,0.35), rgba(0,0,0,0)); }

  #title { position:absolute; top:16px; left:18px; color:rgba(255,255,255,0.9); font-size:15px; z-index:30; }
  #build { position:absolute; top:36px; left:18px; color:rgba(255,255,255,0.6); font-size:11px; z-index:30; }
  #skip { position:absolute; top:14px; right:14px; background:rgba(0,0,0,0.3);
    color:white; font-size:14px; font-weight:600; padding:9px 16px; border-radius:16px;
    z-index:30; transition:transform 0.1s ease; }
  #skip:active { transform:scale(0.92); }


  /* confirm screen: calm, no fanfare */
  #confirm-screen { display:flex; flex-direction:column; align-items:center; justify-content:center;
    background:#1c1c1e; color:white; text-align:center; padding:0 24px; z-index:40; }
  #confirm-check { font-size:48px; opacity:0.9; }
  #confirm-label { font-size:22px; font-weight:600; margin-top:12px; }
  .sub { font-size:15px; opacity:0.6; margin-top:8px; }
  #change { position:absolute; top:14px; right:14px; font-size:15px; opacity:0.8; padding:8px 10px; }
</style></head>
<body>

  <div id="map"></div>
  <div id="shade-top" class="shade"></div>
  <div id="title">How do you feel?</div>
  <div id="build">${BUILD}</div>
  <div id="skip" onclick="skip()">Skip</div>

  <div id="confirm-screen" class="screen">
    <div id="change" onclick="change()">‹ Change</div>
    <div id="confirm-check"></div>
    <div id="confirm-label"></div>
    <div class="sub">tap Close (top-left) to finish</div>
  </div>

<script>
  var WORDS = ${JSON.stringify(words)};
  var QUADS = ${JSON.stringify(quadInfo)};

  // Feel. Tweak these to taste.
  var SPACING = 0.24;       // bubble spacing as a share of the screen width (smaller = more on screen)
  var QUAD_GAP = 0.35;      // extra gap between quadrants, as a share of the spacing
  var BASE_SIZE = 0.97;     // bubble size as a share of the spacing (1 = exactly touching)
  var FOCUS_SCALE = 1.7;    // how big the selected bubble gets
  var SHRINK = 0.6;         // how much its nearest neighbours shrink (0 = not at all)
  var PUSH = 0.45;          // how far neighbours slide aside, as a share of the spacing
  var EASE = 0.22;          // 0..1 per frame: lower = floatier, higher = snappier
  var FRICTION = 0.93;      // momentum after a flick: closer to 1 = glides further
  var SNAP = 0.16;          // how quickly the map settles on the nearest bubble
  var FONT_SIZE = 0.2;      // largest text size as a share of the bubble
  var TEXT_WIDTH = 0.8;     // longest a word may be, as a share of the bubble's width

  var map = document.getElementById('map');

  // Screen-dependent sizes. Measured in layout(), not here: the page loads before
  // Scriptable shows it full screen, so the size at load time is wrong.
  var W, H, S, base, gap, F, minX, maxX, minY, maxY, mapCentre;
  var bubbles = [], selected = null, choosing = false;
  var offset = { x: 0, y: 0 }, velocity = { x: 0, y: 0 };
  var mode = 'snap', target = null, drag = null;

  // --- build the map --------------------------------------------------------
  var measure = document.createElement('canvas').getContext('2d');
  measure.font = '600 100px -apple-system, sans-serif';
  WORDS.forEach(function (w) {
    var el = document.createElement('div');
    el.className = 'bubble';
    el.textContent = w.word;
    el.style.background = w.bg;
    el.style.color = w.fg;
    map.appendChild(el);
    bubbles.push({ el: el, word: w.word, quad: w.quad, row: w.row, col: w.col,
                   perPx: measure.measureText(w.word).width / 100,
                   wx: 0, wy: 0, s: 0, dx: 0, dy: 0 });              // s starts at 0: they grow in
  });

  function layout() {
    if (innerWidth === W && innerHeight === H) return;
    var keep = selected;                       // stay on the same bubble through a resize
    W = innerWidth; H = innerHeight;
    S = W * SPACING; base = S * BASE_SIZE; gap = S * QUAD_GAP;
    F = { x: W / 2, y: H * 0.5 };              // the focus point: middle of the screen
    bubbles.forEach(function (b) {
      b.wx = S * (b.col + 0.5) + (b.col >= 5 ? gap : 0);   // position on the map
      b.wy = S * (b.row + 0.5) + (b.row >= 5 ? gap : 0);
      b.el.style.width = base + 'px';
      b.el.style.height = base + 'px';
      b.el.style.fontSize = Math.min(base * FONT_SIZE, base * TEXT_WIDTH / b.perPx) + 'px';
    });
    mapCentre = { x: S * 5 + gap / 2, y: S * 5 + gap / 2 };
    minX = S * 0.5; maxX = S * 9.5 + gap; minY = minX; maxY = maxX;  // first/last bubble centres
    if (keep) {
      offset.x = F.x - keep.wx; offset.y = F.y - keep.wy; target = keep;
    } else {
      // Start with the middle of the chart (the mildest words) in the centre of the screen.
      offset.x = F.x - mapCentre.x; offset.y = F.y - mapCentre.y; target = nearestTo(F);
    }
    mode = 'snap';
  }
  addEventListener('resize', layout);

  function screenPos(b) { return { x: b.wx + offset.x, y: b.wy + offset.y }; }
  function nearestTo(p) {
    var best = null, bestD = Infinity;
    bubbles.forEach(function (b) {
      var q = screenPos(b), d = Math.hypot(q.x - p.x, q.y - p.y);
      if (d < bestD) { bestD = d; best = b; }
    });
    return best;
  }
  // Past the edge of the map, dragging gets heavy instead of stopping dead.
  function resist(value, low, high) {
    if (value < low) return low - (low - value) * 0.35;
    if (value > high) return high + (value - high) * 0.35;
    return value;
  }

  // --- the frame loop -------------------------------------------------------
  function frame() {
    layout();  // cheap when nothing changed; catches the full-screen size once it's shown
    if (mode === 'coast') {
      offset.x += velocity.x; offset.y += velocity.y;
      velocity.x *= FRICTION; velocity.y *= FRICTION;
      // keep the focus point over the map
      offset.x = resist(offset.x, F.x - maxX, F.x - minX);
      offset.y = resist(offset.y, F.y - maxY, F.y - minY);
      if (Math.hypot(velocity.x, velocity.y) < 0.6) { mode = 'snap'; target = nearestTo(F); }
    } else if (mode === 'snap' && target) {
      offset.x += (F.x - target.wx - offset.x) * SNAP;
      offset.y += (F.y - target.wy - offset.y) * SNAP;
    }

    var now = nearestTo(F);
    if (now !== selected) setSelected(now);

    // Fisheye around the selected bubble: it swells; the others shrink and slide
    // aside, most for its direct neighbours, a little for diagonals.
    var c = screenPos(selected), sigma = S * 0.8;
    bubbles.forEach(function (b) {
      var p = screenPos(b), dx = p.x - c.x, dy = p.y - c.y, d = Math.hypot(dx, dy);
      var targetScale = 1, tx = 0, ty = 0;
      if (b === selected) {
        targetScale = FOCUS_SCALE;
      } else {
        var g = Math.exp(-(d * d) / (2 * sigma * sigma));
        targetScale = 1 - SHRINK * g;
        if (d > 1) { tx = dx / d * S * PUSH * g; ty = dy / d * S * PUSH * g; }
      }
      if (b === selected && choosing) targetScale = FOCUS_SCALE * 0.88;  // a little press
      b.s += (targetScale - b.s) * EASE;
      b.dx += (tx - b.dx) * EASE;
      b.dy += (ty - b.dy) * EASE;
      var x = p.x + b.dx, y = p.y + b.dy;
      if (x < -base || x > W + base || y < -base || y > H + base) {
        b.el.style.visibility = 'hidden';   // off screen: skip the work
        return;
      }
      b.el.style.visibility = 'visible';
      b.el.style.transform = 'translate(' + (x - base / 2) + 'px,' + (y - base / 2) + 'px) scale(' + b.s.toFixed(3) + ')';
      b.el.style.zIndex = Math.round(b.s * 100);  // only orders bubbles among themselves
    });
    requestAnimationFrame(frame);
  }

  function setSelected(b) {
    if (selected) selected.el.classList.remove('selected');
    selected = b;
    b.el.classList.add('selected');
    map.style.backgroundColor = QUADS[b.quad].panel;
  }

  // --- touch: drag to pan, flick to glide, tap to bring a bubble to the centre --
  document.addEventListener('touchmove', function (e) { e.preventDefault(); }, { passive: false });

  map.addEventListener('pointerdown', function (e) {
    e.preventDefault();
    map.setPointerCapture(e.pointerId);
    drag = { startX: e.clientX, startY: e.clientY, ox: offset.x, oy: offset.y, moved: false,
             history: [{ x: e.clientX, y: e.clientY, t: e.timeStamp }] };
    mode = 'drag';
    velocity.x = velocity.y = 0;
  });
  map.addEventListener('pointermove', function (e) {
    if (!drag) return;
    e.preventDefault();
    var dx = e.clientX - drag.startX, dy = e.clientY - drag.startY;
    if (Math.hypot(dx, dy) > 8) drag.moved = true;
    offset.x = resist(drag.ox + dx, F.x - maxX, F.x - minX);
    offset.y = resist(drag.oy + dy, F.y - maxY, F.y - minY);
    drag.history.push({ x: e.clientX, y: e.clientY, t: e.timeStamp });
    if (drag.history.length > 5) drag.history.shift();
  });
  map.addEventListener('pointerup', function (e) {
    if (!drag) return;
    if (!drag.moved) {
      // A tap: on the centre bubble, choose it; on any other, glide it to the centre.
      var hit = hitTest(e.clientX, e.clientY);
      if (hit && hit === selected) {
        choosing = true;
        setTimeout(function () { finish(hit.word); choosing = false; }, 160);
      }
      target = hit || nearestTo(F);
      mode = 'snap';
    } else {
      // A drag: keep its speed and glide to a stop.
      var h = drag.history, first = h[0], last = h[h.length - 1];
      var dt = Math.max(16, last.t - first.t);
      velocity.x = (last.x - first.x) / dt * 16;
      velocity.y = (last.y - first.y) / dt * 16;
      mode = 'coast';
    }
    drag = null;
  });
  map.addEventListener('pointercancel', function () { drag = null; mode = 'snap'; target = nearestTo(F); });

  // The bubble drawn under a point (the biggest one, if they overlap), as you see it on screen.
  function hitTest(x, y) {
    var hit = null;
    bubbles.forEach(function (b) {
      var p = screenPos(b);
      var d = Math.hypot(p.x + b.dx - x, p.y + b.dy - y);
      if (d <= base * b.s / 2 && (!hit || b.s > hit.s)) hit = b;
    });
    return hit;
  }

  // --- result ---------------------------------------------------------------
  function finish(word) {
    document.getElementById('confirm-check').textContent = word ? '✓' : '—';
    document.getElementById('confirm-label').textContent = word ? word : 'Skipped';
    document.getElementById('confirm-screen').classList.add('active');
    document.title = word ? word.toLowerCase() : '__SKIP__';
  }
  function change() {
    document.title = '';  // closing now counts as no choice
    document.getElementById('confirm-screen').classList.remove('active');
  }
  function skip() { finish(''); }

  requestAnimationFrame(frame);
</script>
</body></html>`;

let webView = new WebView();
await webView.loadHTML(fullHTML);
await webView.present(true);  // full screen: can't be swiped away mid-drag

let title = "";
try { title = await webView.evaluateJavaScript("document.title"); } catch (e) { title = ""; }
let selectedMood = (!title || title === "__SKIP__") ? "" : title;

// The output goes straight back to the calling Shortcut (no file). Scriptable
// stays on screen; Journal OS switches back to Shortcuts once it has saved.
Script.setShortcutOutput(JSON.stringify({ mood: selectedMood }));
Script.complete();
