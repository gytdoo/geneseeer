/* How the map answers a mouse wheel, a trackpad swipe and a pinch. Nothing else on the page needs to know: it
   only says when the map is to keep still (held: something on it is being dragged, and would no longer be under
   the pointer).

   A smooth pinch means zooming by fractions without the map re-laying everything at each step. Leaflet has no
   public way to do that; its own touch-screen pinch uses the map's inner _moveStart, _move and _moveEnd, and so
   does this. A swipe slides the map as its drag does (_rawPanBy, held by _limitOffset), and a notch takes a zoom
   under way further (_animateZoom, _onZoomTransitionEnd). That is sound for as long as Leaflet stays the copy in
   vendor/ (1.9.4): check here, and in map.js's view, if it is replaced. */
window.mapGestures = (map, store, held) => {
  // Wheel and trackpad, the way map and drawing apps do it:
  //   mouse wheel      zooms, around the pointer
  //   two-finger swipe pans, in any direction
  //   pinch            zooms (browsers report it as a wheel event with Ctrl held; Ctrl + wheel works the same)
  // A swipe is told from a wheel by its small, often sideways steps; the choice sticks for the whole gesture.
  let wheelMode = null; let wheelAt = 0;
  let pinchUnit = Number(store.get('pinchUnit', 0)) || (/firefox/i.test(navigator.userAgent) ? 0.5 : 3);     // the size of a typical pinch step here
  let pinchSaved = 0;
  // A pinch or a swipe sends many small steps, faster than the screen draws. Doing a full zoom for each one
  // (re-laying every room, cable and label) makes the gesture lag behind the fingers. So, as a touch-screen
  // pinch does: while the gesture lasts the picture is only stretched or slid, once per screen frame, and the
  // map is rebuilt properly a moment after the fingers stop.
  // The words on the map (the rooms' names, a marker's card) keep their size and are put in their places at each
  // step, as the markers are: placing one measures nothing (map.js gives each its place by a size it already knows,
  // and leaves a name too small to show where it is). Stretched with the picture instead, a name would stand at
  // several times its size by the end of a long pinch, and snap back.
  const clampZoom = (z) => Math.max(map.getMinZoom(), Math.min(map.getMaxZoom(), z));
  const REST = 140;         // how long a pinch or a swipe has been quiet before it is over (ms): what it moved is then laid out again, once
  let glide = null;         // a pinch in progress: { zoom, at, frame, done }
  function glideDraw() {
    glide.frame = 0;
    const scale = map.getZoomScale(glide.zoom, map.getZoom());
    const half = map.getSize().divideBy(2);
    const center = map.containerPointToLatLng(half.add(glide.at.subtract(half).multiplyBy(1 - 1 / scale)));
    map._move(center, glide.zoom, { pinch: true, round: false });
  }
  function glideTo(zoom, at) {        // zoom smoothly to this level, keeping the point under the pointer still
    if (!glide) {
      slideEnd();
      if (map._animatingZoom) ended.call(map);    // (a notch's zoom still under way ends where it was going)
      map._stop();
      map._moveStart(true, false);
      glide = { frame: 0 };
    }
    glide.zoom = clampZoom(zoom);
    glide.at = at;
    if (!glide.frame) glide.frame = requestAnimationFrame(glideDraw);
    clearTimeout(glide.done);
    glide.done = setTimeout(() => {
      if (glide.frame) { cancelAnimationFrame(glide.frame); glideDraw(); }
      glide = null;
      map._moveEnd(true);             // now everything is laid out again, once
    }, REST);
  }
  // A swipe moves the map as a drag does: the picture is slid along, once per screen frame, and the map is laid
  // out afresh once, a moment after the fingers stop. Each step is held to the map's limits as it is taken: the
  // floor's edge stops it there, rather than letting it past and bringing it back.
  let slide = null;         // a swipe in progress: { by (what is waiting for the next frame), frame, done }
  function slideBy(dx, dy) {
    if (!slide) {
      map._stop();
      map.fire('movestart');
      slide = { by: L.point(0, 0), frame: 0, done: 0 };
    }
    slide.by = slide.by.add([dx, dy]);
    if (!slide.frame) slide.frame = requestAnimationFrame(slideDraw);
    clearTimeout(slide.done);
    slide.done = setTimeout(slideEnd, REST);
  }
  function slideDraw() {
    slide.frame = 0;
    const step = slide.by.round();
    slide.by = slide.by.subtract(step);           // (what is held back at the edge is not kept for later)
    const allowed = map._limitOffset(step, map.options.maxBounds).round();
    if (allowed.x || allowed.y) { map._rawPanBy(allowed); map.fire('move'); }
  }
  function slideEnd() {
    if (!slide) return;
    if (slide.frame) { cancelAnimationFrame(slide.frame); slideDraw(); }
    clearTimeout(slide.done);
    slide = null;
    map.fire('moveend');
  }
  // A mouse wheel zooms half a level per notch, animated. A notch that comes while the zoom before it is still
  // under way takes that zoom on from where it is going: notches add up, as fast as they come, in one motion.
  // (The library would let it drop. Instead what it is drawing is sent on from wherever it has got to toward the
  // new end, and the zoom ends once, there: not a step at a time, each laid out again before the next.)
  let zoomFrom = 0;         // the zoom a zoom under way began at
  let retargeted = -Infinity;
  map.on('zoomstart', () => { zoomFrom = map.getZoom(); });
  const ended = map._onZoomTransitionEnd;
  map._onZoomTransitionEnd = function () {
    if (performance.now() - retargeted <= 240) return;       // (the end the notch before set is not the end)
    if (this._animatingZoom) this.fire('zoomending');       // (an animated zoom is ending, as map.js is told: see fitLabels)
    ended.call(this);
  };
  function zoomBy(by, at) {
    const going = map._animatingZoom;
    const from = going ? map._animateToZoom : map.getZoom();
    const z = clampZoom(from + by);
    if (glide || Math.abs(z - from) < 0.001) return;
    if (!map._zoomAnimated) { map.setZoomAround(at, z); return; }         // (less movement asked for: at once)
    // What is under the pointer (or will be, where the zoom under way ends) stays under the pointer.
    const off = at.subtract(map.getSize().divideBy(2));
    const there = going ? map.unproject(map.project(map._animateToCenter, from).add(off), from) : map.containerPointToLatLng(at);
    const center = map._limitCenter(map.unproject(map.project(there, z).subtract(off), z), z, map.options.maxBounds);
    if (going) {
      retargeted = performance.now();
      map._zoom = zoomFrom;                       // (each layer works out its way there from where the zoom began)
    } else {
      slideEnd();
      map._stop();
      map._moveStart(true, false);
    }
    map._animateZoom(center, z, true);
  }
  map.getContainer().addEventListener('wheel', (e) => {
    if (e.target.closest('.leaflet-control')) return;
    e.preventDefault();
    if (held()) return;
    const now = performance.now();
    if (now - wheelAt > 250) wheelMode = e.deltaMode !== 0 || (e.deltaX === 0 && Math.abs(e.deltaY) >= 40) ? 'wheel' : 'swipe';
    wheelAt = now;
    const at = map.mouseEventToContainerPoint(e);
    const notch = () => zoomBy(-Math.sign(e.deltaY) * 0.5, at);        // a real mouse wheel
    if (e.ctrlKey || e.metaKey) {
      if (e.deltaMode || Math.abs(e.deltaY) >= 50) {
        notch();
      } else if (e.deltaY) {
        // A trackpad pinch. Browsers disagree by a wide margin on how big one step of a pinch is, so steps are
        // measured against what is typical in this browser, which is learned slowly and remembered.
        pinchUnit = Math.min(20, Math.max(0.02, pinchUnit * 0.93 + Math.abs(e.deltaY) * 0.07));
        if (now - pinchSaved > 1000) { pinchSaved = now; store.set('pinchUnit', pinchUnit); }
        const step = Math.max(-0.3, Math.min(0.3, (e.deltaY / pinchUnit) * 0.036));
        glideTo((glide ? glide.zoom : map.getZoom()) - step, at);
      }
    } else if (wheelMode === 'wheel') {
      notch();
    } else if (!glide) {
      slideBy(e.deltaX, e.deltaY);
    }
  }, { passive: false });
  // Safari reports a trackpad pinch as gesture events instead. (An iPhone sends them for two fingers on its screen
  // too, and those the map already follows as touches: with a finger down, the pinch is left to that.)
  let pinchFrom = null; let fingers = 0;
  for (const touch of ['touchstart', 'touchend', 'touchcancel']) map.getContainer().addEventListener(touch, (e) => { fingers = e.touches.length; }, { passive: true });
  map.getContainer().addEventListener('gesturestart', (e) => { e.preventDefault(); pinchFrom = fingers ? null : map.getZoom(); });
  map.getContainer().addEventListener('gesturechange', (e) => {
    e.preventDefault();
    if (pinchFrom !== null && !held()) glideTo(pinchFrom + Math.log2(e.scale), map.mouseEventToContainerPoint(e));
  });
  map.getContainer().addEventListener('gestureend', () => { pinchFrom = null; });
};
