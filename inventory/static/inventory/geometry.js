/* Plain geometry for the map page. Points are [x, y] in feet; nothing here knows about the map or the page.
   (The server's side of the same rules is inventory/geometry.py.) */
window.geo = (() => {
  const round = (n) => Math.round(n * 2) / 2;      // everything sits on a half-foot grid

  // The area of an outline, in square feet.
  const area = (pts) => Math.abs(pts.reduce((sum, [x, y], i) => {
    const [nx, ny] = pts[(i + 1) % pts.length];
    return sum + x * ny - nx * y;
  }, 0)) / 2;

  // Is (x, y) inside the outline?
  const inside = (pts, x, y) => {
    let hit = false;
    for (let i = 0, j = pts.length - 1; i < pts.length; j = i++) {
      const [xi, yi] = pts[i]; const [xj, yj] = pts[j];
      if ((yi > y) !== (yj > y) && x < (xj - xi) * (y - yi) / (yj - yi) + xi) hit = !hit;
    }
    return hit;
  };

  // How far the points reach each way: { x: [least, most], y: [least, most] }.
  const reach = (pts) => {
    const xs = pts.map((p) => p[0]); const ys = pts.map((p) => p[1]);
    return { x: [Math.min(...xs), Math.max(...xs)], y: [Math.min(...ys), Math.max(...ys)] };
  };
  // [width, height] of the box around the points.
  const size = (pts) => { const r = reach(pts); return [round(r.x[1] - r.x[0]), round(r.y[1] - r.y[0])]; };

  // {x, y, w, h} when the outline is a plain upright rectangle, otherwise null.
  const rectOf = (pts) => {
    if (pts.length !== 4) return null;
    const xs = new Set(pts.map((p) => round(p[0]))); const ys = new Set(pts.map((p) => round(p[1])));
    if (xs.size !== 2 || ys.size !== 2) return null;
    const [w, h] = size(pts); const r = reach(pts);
    return { x: round(r.x[0]), y: round(r.y[0]), w, h };
  };

  // The biggest upright rectangle that fits inside the outline; a room's label goes in its middle.
  // (The middle of an L- or T-shaped room can fall outside the room.)
  // The lines its corners lie on cut the floor into cells, each wholly inside the room or wholly outside. Each
  // cell is looked at once; then, row by row, the widest run of columns that has stayed inside for longest is
  // found. For an outline of very many corners only some of the lines are kept (24 each way at most), which
  // gives a good box rather than the best one: trying every pair of lines takes minutes for a drive traced
  // with a hundred corners.
  const labelBox = (pts) => {
    const lines = (values) => {
      const all = [...new Set(values)].sort((a, b) => a - b);
      return all.length <= 24 ? all : Array.from({ length: 24 }, (_, i) => all[Math.round((i * (all.length - 1)) / 23)]);
    };
    const xs = lines(pts.map((p) => p[0])); const ys = lines(pts.map((p) => p[1]));
    let best = { x: xs[0], y: ys[0], w: xs[xs.length - 1] - xs[0], h: ys[ys.length - 1] - ys[0], area: 0 };
    const from = new Array(xs.length - 1).fill(-1);       // for each column, the row its unbroken run of inside cells began at; -1 when the cell in this row is outside
    for (let row = 0; row < ys.length - 1; row++) {
      for (let col = 0; col < xs.length - 1; col++) {
        const here = inside(pts, (xs[col] + xs[col + 1]) / 2, (ys[row] + ys[row + 1]) / 2);
        from[col] = !here ? -1 : from[col] < 0 ? row : from[col];
      }
      for (let i = 0; i < xs.length - 1; i++) {
        let lowest = -1;
        for (let j = i; j < xs.length - 1 && from[j] >= 0; j++) {          // columns i to j, as far down as all of them reach
          lowest = Math.max(lowest, from[j]);
          const a = (xs[j + 1] - xs[i]) * (ys[row + 1] - ys[lowest]);
          if (a > best.area) best = { x: xs[i], y: ys[lowest], w: xs[j + 1] - xs[i], h: ys[row + 1] - ys[lowest], area: a };
        }
      }
    }
    return best;
  };

  // Do two outlines share floor space? Sharing a wall or a corner does not count. (The server has the last word,
  // with the same rule: overlap in geometry.py. This one is for showing it before anything is sent.)
  const EPS = 1e-6;
  const cross = (o, a, b) => (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]);
  const edges = (pts) => pts.map((p, i) => [p, pts[(i + 1) % pts.length]]);
  const onEdge = (p, a, b) => Math.abs(cross(a, b, p)) <= EPS
    && Math.min(a[0], b[0]) - EPS <= p[0] && p[0] <= Math.max(a[0], b[0]) + EPS
    && Math.min(a[1], b[1]) - EPS <= p[1] && p[1] <= Math.max(a[1], b[1]) + EPS;
  const within = (p, pts) => !edges(pts).some(([a, b]) => onEdge(p, a, b)) && inside(pts, p[0], p[1]);       // strictly inside
  // Points that are in or on an outline: its corners, the midpoints between them (of its edges only, for a many-cornered one), and its middle.
  const samples = (pts) => {
    const mid = (a, b) => [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
    const between = pts.length > 24 ? edges(pts).map(([a, b]) => mid(a, b)) : pts.flatMap((a, i) => pts.slice(i + 1).map((b) => mid(a, b)));
    const middle = [pts.reduce((sum, p) => sum + p[0], 0) / pts.length, pts.reduce((sum, p) => sum + p[1], 0) / pts.length];
    return [...pts, ...between, middle].filter((p) => edges(pts).some(([a, b]) => onEdge(p, a, b)) || inside(pts, p[0], p[1]));
  };
  const overlaps = (a, b) => {
    const ra = reach(a); const rb = reach(b);
    if (ra.x[1] <= rb.x[0] + EPS || rb.x[1] <= ra.x[0] + EPS || ra.y[1] <= rb.y[0] + EPS || rb.y[1] <= ra.y[0] + EPS) return false;      // not even their boxes meet
    const corners = (pts) => pts.map((p) => p.join()).sort().join(' ');
    if (corners(a) === corners(b)) return true;           // the same outline twice
    const apart = (d1, d2) => (d1 > EPS && d2 < -EPS) || (d1 < -EPS && d2 > EPS);
    const crossing = edges(a).some(([p1, p2]) => edges(b).some(([p3, p4]) =>
      apart(cross(p3, p4, p1), cross(p3, p4, p2)) && apart(cross(p1, p2, p3), cross(p1, p2, p4))));
    return crossing || samples(a).some((p) => within(p, b)) || samples(b).some((p) => within(p, a));
  };

  // How far a point is from an outline: from the nearest place on its nearest side.
  const apart = (pts, x, y) => Math.min(...edges(pts).map(([a, b]) => {
    const dx = b[0] - a[0]; const dy = b[1] - a[1];
    const t = Math.max(0, Math.min(1, ((x - a[0]) * dx + (y - a[1]) * dy) / ((dx * dx + dy * dy) || 1)));
    return Math.hypot(x - a[0] - t * dx, y - a[1] - t * dy);
  }));

  // The length of a path through the points, to the nearest foot.
  const pathLength = (pts) => Math.round(pts.slice(1).reduce((sum, p, i) => sum + Math.hypot(p[0] - pts[i][0], p[1] - pts[i][1]), 0));

  // Level, upright or at 45 degrees?
  const straight = (dx, dy) => Math.abs(dx) < 0.01 || Math.abs(dy) < 0.01 || Math.abs(Math.abs(dx) - Math.abs(dy)) < 0.01;

  // Shift one stretch of a path sideways, toward (x, y). The stretches either side lengthen or shorten to meet
  // it; the two ends of the path never move, so a stretch touching one gains a corner instead.
  const shiftSegment = (chain, k, x, y) => {
    const a = chain[k]; const b = chain[k + 1];
    const len = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1;
    const n = [-(b[1] - a[1]) / len, (b[0] - a[0]) / len];
    const t = (x - a[0]) * n[0] + (y - a[1]) * n[1];
    const s = [round(n[0] * t), round(n[1] * t)];
    const a2 = [a[0] + s[0], a[1] + s[1]]; const b2 = [b[0] + s[0], b[1] + s[1]];
    const meet = (p, q) => {          // where the line through p and q crosses the shifted stretch
      const d1 = [q[0] - p[0], q[1] - p[1]]; const d2 = [b2[0] - a2[0], b2[1] - a2[1]];
      const den = d1[0] * d2[1] - d1[1] * d2[0];
      if (Math.abs(den) < 1e-6) return null;           // they run the same way: no crossing
      const u = ((a2[0] - p[0]) * d2[1] - (a2[1] - p[1]) * d2[0]) / den;
      return [round(p[0] + u * d1[0]), round(p[1] + u * d1[1])];
    };
    const left = k > 0 ? meet(chain[k - 1], a) : null;
    const right = k + 2 < chain.length ? meet(b, chain[k + 2]) : null;
    const pts = [...chain.slice(0, k), ...(left ? [left] : [a, a2]), ...(right ? [right] : [b2, b]), ...chain.slice(k + 2)];
    const out = [pts[0]];              // drop doubled points and corners that are no longer corners
    pts.slice(1).forEach((p, i) => {
      const last = out[out.length - 1];
      if (p[0] === last[0] && p[1] === last[1] && i < pts.length - 2) return;
      out.push(p);
    });
    return out.filter((p, i) => {
      if (i === 0 || i === out.length - 1) return true;
      const [q, r] = [out[i - 1], out[i + 1]];
      const cross = (p[0] - q[0]) * (r[1] - p[1]) - (p[1] - q[1]) * (r[0] - p[0]);
      const along = (p[0] - q[0]) * (r[0] - p[0]) + (p[1] - q[1]) * (r[1] - p[1]);
      return Math.abs(cross) > 1e-6 || along <= 0;
    });
  };

  return { round, area, inside, apart, reach, size, rectOf, labelBox, overlaps, pathLength, straight, shiftSegment };
})();
