// Dragging a slot of a list to another place, by mouse or by touch. Needs ui.js (DL.onHold).
//
//   DL.reorder(root, {
//     selector,              // the list's slots inside `root`, in order
//     range(from),           // [first, last] index the slot may go to; the drag stops there
//     onMove(from, to),      // while dragging: draw the list as if `from` were at `to`
//     onDrop(from, to),      // let go: `to` may equal `from`
//     onCancel(from),        // interrupted (Esc, a system gesture, the window lost focus): undo
//   })
//
// A mouse drags at once; a finger holds first, so that a swipe over the list still scrolls the
// page. The callbacks must redraw the slots in place: a slot that is replaced under the finger
// ends the drag. Every drag ends in exactly one onDrop or onCancel.
(() => {
  const DL = window.DL;
  const MOUSE_SLOP = 5;

  DL.reorder = (root, { selector, range, onMove, onDrop, onCancel }) => {
    let press = null; // a pointer is down on a slot
    let drag = null; // and has picked it up

    const slots = () => [...root.querySelectorAll(selector)];

    function pickUp() {
      if (!press || drag) return;
      const from = slots().indexOf(press.el);
      if (from < 0) return;
      const [first, last] = range(from);
      drag = { from, to: from, first, last };
      onMove(from, from);
    }
    function follow(x, y) {
      const list = slots();
      if (!press.el.isConnected || drag.last >= list.length) return finish(false);
      // The slot nearest to the pointer, then kept within the range: the list may wrap over
      // several rows, where the nearest allowed slot can be one far from the range's end.
      let best = Infinity;
      let near = drag.to;
      list.forEach((el, i) => {
        const r = el.getBoundingClientRect();
        const d = Math.hypot(Math.max(r.left - x, 0, x - r.right), Math.max(r.top - y, 0, y - r.bottom));
        if (d < best) { best = d; near = i; }
      });
      const to = Math.min(Math.max(near, drag.first), drag.last);
      if (to !== drag.to) {
        drag.to = to;
        onMove(drag.from, to);
      }
    }
    function finish(dropped) {
      const d = drag;
      press = drag = null;
      if (!d) return;
      if (dropped) onDrop(d.from, d.to);
      else onCancel(d.from);
    }

    root.addEventListener("pointerdown", (e) => {
      if (!e.isPrimary || e.button !== 0) return;
      finish(false); // a drag whose end never arrived
      const el = e.target.closest(selector);
      if (el) press = { el, id: e.pointerId, mouse: e.pointerType === "mouse", x: e.clientX, y: e.clientY };
    });
    DL.onHold(root, selector, pickUp);
    window.addEventListener("pointermove", (e) => {
      if (e.pointerId !== press?.id) return;
      if (!drag && press.mouse && Math.hypot(e.clientX - press.x, e.clientY - press.y) > MOUSE_SLOP) pickUp();
      if (drag) follow(e.clientX, e.clientY);
    });
    // While a slot is held the finger moves it, not the page.
    root.addEventListener("touchmove", (e) => { if (drag && e.cancelable) e.preventDefault(); }, { passive: false });
    window.addEventListener("pointerup", (e) => {
      if (e.pointerId !== press?.id) return;
      if (drag && press.mouse) {
        // The click that follows a mouse drag isn't a click on what lies under the pointer.
        const swallow = (c) => { c.stopPropagation(); c.preventDefault(); };
        window.addEventListener("click", swallow, { capture: true, once: true });
        setTimeout(() => window.removeEventListener("click", swallow, true), 50);
      }
      finish(true);
    });
    window.addEventListener("pointercancel", (e) => { if (e.pointerId === press?.id) finish(false); });
    window.addEventListener("blur", () => finish(false));
    window.addEventListener("keydown", (e) => { if (e.key === "Escape") finish(false); });
  };
})();
