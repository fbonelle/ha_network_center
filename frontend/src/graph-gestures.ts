// Keep the graph point under the pointer fixed when zoom changes the canvas origin.
function bindGraphGestures(view: HTMLElement, plane: HTMLElement, zoom: () => number,
                           setZoom: (value: number) => void, min: number, max: number) {
  view.addEventListener("wheel", event => {
    if (!(event.ctrlKey || event.metaKey) || !event.deltaY) return;
    event.preventDefault();
    const before = plane.getBoundingClientRect();
    if (!before.width || !before.height) return;
    const x = (event.clientX - before.left) / before.width;
    const y = (event.clientY - before.top) / before.height;
    const unit = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? view.clientHeight : 1;
    const current = zoom();
    const next = Math.min(max, Math.max(min, current * Math.exp(-event.deltaY * unit * .003)));
    if (current === next) return;
    setZoom(next);
    const after = plane.getBoundingClientRect();
    view.scrollBy(after.left + x * after.width - event.clientX, after.top + y * after.height - event.clientY);
  }, {passive:false});

  let drag: {id:number; x:number; y:number; left:number; top:number} | undefined;
  view.addEventListener("pointerdown", event => {
    if (event.pointerType !== "mouse" || drag || (event.button !== 0 && event.button !== 1)) return;
    if (event.button === 0 && (event.target as Element).closest("button,a,input,select,[draggable=true]")) return;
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
