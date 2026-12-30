// The build as the game's shop shows it, to arrange its categories: a scaled copy of the game's
// panel with the buttons under it. It is laid out at the game's own size and scaled as a whole,
// so that everything breaks where it does in the game, on any screen. Needs ui.js, reorder.js and build-layout.js.
//
//   const view = DL.layoutEditor(root, {
//     boxes(),          // [{ name, description, optional, items: [item id], width, height }]
//     auto(),           // whether the widths are the automatic ones
//     onMove(from, to), // a box goes to another place
//     onWidth(i, w),    // a box gets a width, by dragging its edge or with the buttons
//     onAuto(),         // back to the automatic layout
//   })
//   view.render()       // draw boxes() again; the callbacks' owner calls it after a change
(() => {
  const DL = window.DL;
  const L = window.BuildLayout;
  const { esc } = DL;
  // Widths a box can be set to: whole items, and the full row.
  const WIDTHS = [...Array.from({ length: L.MAX_COLUMNS }, (_, i) => L.widthFor(i + 1)), L.MAX_WIDTH];

  DL.layoutEditor = (root, { boxes, auto, onMove, onWidth, onAuto }) => {
    root.innerHTML = `<div class="lay-scroll"><div class="lay-size"><div class="lay-panel" role="group" aria-label="Layout in the game's shop"></div></div></div>
      <div class="lay-bar" aria-live="polite"></div>
      <div class="lay-tools"><button type="button" class="btn ghost" data-lay="auto"></button><button type="button" class="btn ghost" data-lay="zoom" aria-pressed="false">Zoom in</button></div>`;
    const scroll = root.querySelector(".lay-scroll");
    const panel = root.querySelector(".lay-panel");
    const bar = root.querySelector(".lay-bar");
    let list = [];
    let picked = null;
    let zoomed = false;
    let unit = 1;
    let resize = null; // the edge being dragged: { id, i, x, from, width }

    const boxEls = () => [...panel.querySelectorAll(".lay-box")];
    const px = (n) => `${Number(n)}px`;

    function scale() {
      const width = scroll.clientWidth;
      if (!width) return;
      unit = Math.min(1, zoomed ? Math.max(0.66, width / L.ROW) : width / L.ROW);
      panel.style.transform = `scale(${unit})`;
      panel.style.setProperty("--k", 1 / unit); // for what keeps its size on screen
      const size = panel.parentElement.style;
      size.width = `${panel.offsetWidth * unit}px`;
      size.height = `${panel.offsetHeight * unit}px`;
      root.querySelector('[data-lay="zoom"]').hidden = width / L.ROW > 0.66;
      // Not while it is held: touch events end with the element they began on.
      if (!resize) drawEdge();
    }
    const watch = new ResizeObserver(scale);
    watch.observe(scroll);
    watch.observe(panel);

    const step = (w, dir) => (dir > 0 ? WIDTHS.find((x) => x > w + 1) : WIDTHS.findLast((x) => x < w - 1));

    /** The handle on the picked box's right edge, where the box is large enough to leave room to hold it. */
    function drawEdge() {
      panel.querySelector(".lay-edge")?.remove();
      const el = boxEls()[picked];
      if (el && el.offsetWidth * unit >= 96) el.insertAdjacentHTML("beforeend", '<span class="lay-edge"></span>');
    }
    function drawBar() {
      const b = list[picked];
      const touch = window.matchMedia("(pointer: coarse)").matches;
      root.querySelector('[data-lay="auto"]').disabled = auto();
      root.querySelector('[data-lay="auto"]').textContent = auto() ? "Arranged automatically" : "Arrange automatically";
      if (!b) {
        bar.innerHTML = `<p class="muted small">${touch ? "Tap a box to resize it. Hold it and slide to move it. Zoom in if a box is too small to hit." : "Click a box to resize it, drag it to move it."}</p>`;
        return;
      }
      const c = L.columns(b.width);
      bar.innerHTML = `<p><b>${esc(L.title(b.name) || "Items")}</b> <span class="muted small">${c} item${c === 1 ? "" : "s"} wide</span></p>
        <div class="lay-actions"><button type="button" class="btn ghost" data-lay="-1" ${picked ? "" : "disabled"}>← Earlier</button>
        <button type="button" class="btn ghost" data-lay="1" ${picked < list.length - 1 ? "" : "disabled"}>Later →</button>
        <button type="button" class="btn ghost" data-lay="narrower" ${step(b.width, -1) ? "" : "disabled"}>Narrower</button>
        <button type="button" class="btn ghost" data-lay="wider" ${step(b.width, 1) ? "" : "disabled"}>Wider</button></div>`;
    }
    function render() {
      list = boxes();
      if (picked !== null && picked >= list.length) picked = null;
      panel.innerHTML = list.map((b, i) => `<div class="lay-box${b.optional ? " optional" : ""}${i === picked ? " on" : ""}" role="button" tabindex="0" aria-pressed="${i === picked}" aria-label="${esc(L.title(b.name) || "Items")}" style="width:${px(b.width)}${b.height ? `;height:${px(b.height)}` : ""}">
          <div class="lay-head"><span class="lay-name">${esc(L.title(b.name))}</span>${b.optional ? '<span class="lay-opt">Optional</span>' : ""}${b.description.trim() ? `<span class="lay-text">${esc(b.description.trim())}</span>` : ""}</div>
          <div class="lay-items">${b.items.map((id) => {
            const it = DL.items.get(id);
            return `<span class="lay-item slot-${esc(it?.slot)}${it?.active ? " active" : ""}"><img src="${esc(it?.image)}" alt="" draggable="false"><span>${esc(it?.name)}</span></span>`;
          }).join("")}</div></div>`).join("");
      scale();
      drawBar();
    }

    // ---- picking, buttons ----
    const pick = (el) => {
      const i = boxEls().indexOf(el);
      picked = picked === i ? null : i;
      boxEls().forEach((x, k) => { x.classList.toggle("on", k === picked); x.setAttribute("aria-pressed", k === picked); });
      drawEdge();
      drawBar();
    };
    panel.addEventListener("click", (e) => {
      if (e.target.closest(".lay-edge")) return;
      const el = e.target.closest(".lay-box");
      if (el) pick(el);
    });
    panel.addEventListener("keydown", (e) => {
      if ((e.key !== "Enter" && e.key !== " ") || !e.target.matches(".lay-box")) return;
      e.preventDefault();
      pick(e.target);
    });
    function move(from, to) {
      picked = to;
      if (from === to) render();
      else onMove(from, to);
    }
    root.addEventListener("click", (e) => {
      const act = e.target.closest("[data-lay]")?.dataset.lay;
      if (!act) return;
      if (act === "auto") onAuto();
      else if (act === "zoom") {
        zoomed = !zoomed;
        e.target.textContent = zoomed ? "Zoom out" : "Zoom in";
        e.target.setAttribute("aria-pressed", zoomed);
        scale();
      } else if (act === "narrower" || act === "wider") onWidth(picked, step(list[picked].width, act === "wider" ? 1 : -1));
      else move(picked, picked + Number(act));
      // The bar is drawn again: keep a keyboard's place in it.
      bar.querySelector(`[data-lay="${act}"]:enabled`)?.focus({ preventScroll: true });
    });

    // ---- moving a box ----
    DL.reorder(panel, {
      selector: ".lay-box",
      range: () => [0, list.length - 1],
      // The boxes differ in size, so they stay where they are and a line shows where it would go.
      onMove(from, to) {
        boxEls().forEach((el, i) => {
          el.classList.toggle("held", i === from);
          el.classList.toggle("drop-before", i === to && to < from);
          el.classList.toggle("drop-after", i === to && to > from);
        });
      },
      onDrop: move,
      onCancel: render,
    });

    // ---- dragging the right edge ----
    const endResize = (keep) => {
      const r = resize;
      if (!r) return;
      resize = null;
      if (keep && r.width !== r.from) onWidth(r.i, r.width);
      else render();
    };
    panel.addEventListener("pointerdown", (e) => {
      if (!e.target.closest(".lay-edge") || !e.isPrimary || e.button !== 0) return;
      e.stopImmediatePropagation(); // not the start of moving the box
      e.preventDefault();
      resize = { id: e.pointerId, i: picked, x: e.clientX, from: list[picked].width, width: list[picked].width };
    }, true);
    window.addEventListener("pointermove", (e) => {
      if (e.pointerId !== resize?.id) return;
      const el = boxEls()[resize.i];
      if (!el) return endResize(false);
      const want = resize.from + (e.clientX - resize.x) / unit;
      const width = WIDTHS.reduce((a, w) => (Math.abs(w - want) < Math.abs(a - want) ? w : a));
      resize.width = Math.abs(want - resize.from) < 12 ? resize.from : width;
      el.style.width = px(resize.width);
      el.style.height = "";
    });
    window.addEventListener("pointerup", (e) => { if (e.pointerId === resize?.id) endResize(true); });
    window.addEventListener("pointercancel", (e) => { if (e.pointerId === resize?.id) endResize(false); });
    window.addEventListener("blur", () => endResize(false));
    window.addEventListener("keydown", (e) => { if (e.key === "Escape") endResize(false); });

    return { render };
  };
})();
