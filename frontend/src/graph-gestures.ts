// Zoom a drawing with the wheel or with two fingers, and move it with the mouse. The point under
// the pointer, or between the two fingers, stays in place while the canvas grows or shrinks.
function bindGraphGestures(view: HTMLElement, plane: HTMLElement, zoom: () => number,
                           setZoom: (value: number, settled: boolean) => void, min: number, max: number) {
  const within = (value: number) => Math.min(max, Math.max(min, value));
  /** The place of a point of the screen on the drawing, from 0 to 1 on each axis; none before it is drawn. */
  const placeOf = (clientX: number, clientY: number) => {
    const box = plane.getBoundingClientRect();
    return box.width && box.height ? {x: (clientX - box.left) / box.width, y: (clientY - box.top) / box.height} : undefined;
  };
  /** Scroll so that a place of the drawing stands under a point of the screen. */
  const holdUnder = (place: {x: number; y: number}, clientX: number, clientY: number) => {
    const box = plane.getBoundingClientRect();
    view.scrollBy(box.left + place.x * box.width - clientX, box.top + place.y * box.height - clientY);
  };

  view.addEventListener("wheel", event => {
    if (!(event.ctrlKey || event.metaKey) || !event.deltaY) return;
    event.preventDefault();
    const place = placeOf(event.clientX, event.clientY);
    if (!place) return;
    const unit = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? view.clientHeight : 1;
    const current = zoom();
    const next = within(current * Math.exp(-event.deltaY * unit * .003));
    if (current === next) return;
    setZoom(next, true);
    holdUnder(place, event.clientX, event.clientY);
  }, {passive:false});

  // Two fingers spread or brought together zoom, and move the drawing with them; one finger keeps
  // scrolling it, as the browser does by itself (see touch-action in the styles).
  let pinch: {spread: number; zoom: number; place: {x: number; y: number}} | undefined;
  let fingers: {x: number; y: number; spread: number} | undefined;
  let frame = 0;
  const read = (touches: TouchList) => ({
    x: (touches[0].clientX + touches[1].clientX) / 2,
    y: (touches[0].clientY + touches[1].clientY) / 2,
    spread: Math.hypot(touches[0].clientX - touches[1].clientX, touches[0].clientY - touches[1].clientY),
  });
  /** Draw where the fingers are now: once per frame, however many moves the screen reports. */
  const follow = () => {
    frame = 0;
    // A drawing replaced under the fingers has no place left to hold.
    if (!pinch || !fingers || !view.isConnected) return;
    const next = within(pinch.zoom * fingers.spread / pinch.spread);
    if (next !== zoom()) setZoom(next, false);
    holdUnder(pinch.place, fingers.x, fingers.y);
  };
  view.addEventListener("touchstart", event => {
    if (event.touches.length !== 2) { pinch = undefined; return; }
    const start = read(event.touches), place = placeOf(start.x, start.y);
    if (!place || !start.spread) return;
    if (event.cancelable) event.preventDefault();
    fingers = start;
    pinch = {spread: start.spread, zoom: zoom(), place};
  }, {passive:false});
  view.addEventListener("touchmove", event => {
    if (!pinch || event.touches.length !== 2) return;
    if (event.cancelable) event.preventDefault();
    fingers = read(event.touches);
    frame ||= requestAnimationFrame(follow);
  }, {passive:false});
  for (const end of ["touchend", "touchcancel"]) {
    view.addEventListener(end, () => {
      if (!pinch) return;
      if (frame) { cancelAnimationFrame(frame); follow(); }
      // The zoom the fingers leave is the one that counts: it is told once, not at every frame.
      if (view.isConnected && zoom() !== pinch.zoom) setZoom(zoom(), true);
      pinch = undefined;
    });
  }

  let drag: {id:number; x:number; y:number; left:number; top:number} | undefined;
  view.addEventListener("pointerdown", event => {
    if (event.pointerType !== "mouse" || drag || (event.button !== 0 && event.button !== 1)) return;
    if (event.button === 0 && (event.target as Element).closest("button,a,input,select,[draggable=true],[data-hub]")) return;
    if (view.scrollWidth <= view.clientWidth && view.scrollHeight <= view.clientHeight) return;
    event.preventDefault();
    view.setPointerCapture(event.pointerId);
    drag = {id:event.pointerId,x:event.clientX,y:event.clientY,left:view.scrollLeft,top:view.scrollTop};
    view.style.cursor = "grabbing";
  });
  view.addEventListener("pointermove", event => {
    if (drag?.id === event.pointerId && drag)
      view.scrollTo(drag.left + drag.x - event.clientX, drag.top + drag.y - event.clientY);
  });
  view.addEventListener("lostpointercapture", () => { drag = undefined; view.style.cursor = ""; });
}

/** What a drawing does with the hub the reader carries: distances are those of the drawing, before its zoom. */
interface HubCarrying {
  lift(id: string): void;
  carry(id: string, dx: number, dy: number): void;
  drop(id: string, dx: number, dy: number): void;
}

/**
 * Move a hub (an element with `data-hub`) and what surrounds it: dragged with the mouse, held then
 * dragged with a finger, so that a finger that slides at once still scrolls the drawing, or with
 * Shift and the arrows from the keyboard.
 */
function bindHubCarrying(view: HTMLElement, zoom: () => number, hub: HubCarrying) {
  const hold = 420, slack = {mouse: 4, touch: 9}, stride = 24;
  let press: {pointer: number; hub: string; x: number; y: number; dx: number; dy: number; lifted: boolean; mouse: boolean; timer: number} | undefined;
  /** The click that ends a move opens nothing. */
  let moved = false;
  const lift = () => {
    if (!press || press.lifted) return;
    // The drawing was replaced under the finger while it waited: there is nothing left to hold.
    if (!view.isConnected) { press = undefined; return; }
    press.lifted = moved = true;
    window.clearTimeout(press.timer);
    view.setPointerCapture(press.pointer);
    // A short tick under the finger, where the phone can give one, says that the hub is held.
    if (!press.mouse) navigator.vibrate?.(12);
    hub.lift(press.hub);
  };
  const end = (keep: boolean) => {
    if (!press) return;
    const {lifted, dx, dy, hub: id, timer} = press;
    window.clearTimeout(timer);
    press = undefined;
    if (lifted) hub.drop(id, keep ? dx : 0, keep ? dy : 0);
  };
  view.addEventListener("pointerdown", event => {
    // A second finger zooms: the hub goes back to its place.
    if (press) { end(false); return; }
    moved = false;
    const target = (event.target as Element).closest<HTMLElement>("[data-hub]"), mouse = event.pointerType === "mouse";
    if (!target || (mouse && event.button !== 0)) return;
    press = {pointer: event.pointerId, hub: target.dataset.hub!, x: event.clientX, y: event.clientY, dx: 0, dy: 0, lifted: false, mouse,
      timer: mouse ? 0 : window.setTimeout(lift, hold)};
  });
  view.addEventListener("pointermove", event => {
    if (!press || press.pointer !== event.pointerId) return;
    // A button let go beyond the window ends the move it had begun.
    if (press.mouse && !event.buttons) { end(press.lifted); return; }
    const x = event.clientX - press.x, y = event.clientY - press.y;
    if (!press.lifted) {
      if (Math.hypot(x, y) < slack[press.mouse ? "mouse" : "touch"]) return;
      if (!press.mouse) { end(false); return; }
      lift();
    }
    press.dx = x / zoom();
    press.dy = y / zoom();
    hub.carry(press.hub, press.dx, press.dy);
  });
  view.addEventListener("pointerup", event => { if (press?.pointer === event.pointerId) end(true); });
  view.addEventListener("pointercancel", event => { if (press?.pointer === event.pointerId) end(false); });
  // While a finger holds a hub, the drawing does not scroll under it.
  view.addEventListener("touchmove", event => { if (press?.lifted && event.cancelable) event.preventDefault(); }, {passive: false});
  view.addEventListener("contextmenu", event => { if (press && !press.mouse) event.preventDefault(); });
  view.addEventListener("click", event => {
    // A click of the keyboard ends no move.
    if (!moved || !event.detail) return;
    moved = false;
    event.preventDefault();
    event.stopPropagation();
  }, {capture: true});
  view.addEventListener("keydown", event => {
    const way = {ArrowRight: [1, 0], ArrowLeft: [-1, 0], ArrowDown: [0, 1], ArrowUp: [0, -1]}[event.key];
    const target = (event.target as Element).closest<HTMLElement>("[data-hub]");
    if (!way || !target || !event.shiftKey) return;
    event.preventDefault();
    hub.drop(target.dataset.hub!, way[0] * stride, way[1] * stride);
  });
}
