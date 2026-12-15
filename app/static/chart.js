// Details box for the server-rendered score charts (charts.score_trend / adjusted_trend). Each match is
// an <a class="hit"> column carrying its details as data-* attributes; this shows them nicer than the
// native tooltip and moves a crosshair. With a mouse: hover shows them, a click opens the match. By
// touch: a tap shows them (with a link to the match), a second tap on the same match opens it, a tap
// outside the chart closes them. Without script every column is a plain link to its match.
(function () {
  const VIEW_W = 720;

  function row(tip, key, label, value, strong) {
    const r = document.createElement('div');
    r.className = 'tip-row';
    const k = document.createElement('i');
    k.className = key;
    const v = document.createElement(strong ? 'strong' : 'span');
    v.textContent = value;
    const l = document.createElement('span');
    l.className = 'muted';
    l.textContent = label;
    r.append(k, v, l);
    tip.append(r);
  }

  for (const wrap of document.querySelectorAll('.chart-wrap')) {
    const svg = wrap.querySelector('svg');
    const tip = wrap.querySelector('.chart-tip');
    const cross = svg.querySelector('.crosshair');
    const ring = svg.querySelector('.focus-ring');
    const adjusted = wrap.dataset.kind === 'adjusted';
    let shown = null;
    let touch = false; // the pointer last put down on the chart was a finger
    let tapped = null; // by touch: the match whose details a tap opened

    function show(hit) {
      if (shown === hit) return;
      shown = hit;
      const d = hit.dataset;
      tip.replaceChildren();
      const head = document.createElement('div');
      head.className = 'tip-head';
      head.textContent = `${d.hero} · ${d.result}`;
      const date = document.createElement('div');
      date.className = 'muted';
      date.textContent = d.length ? `${d.date} · ${d.length} long` : d.date;
      tip.append(head, date);
      if (adjusted) {
        row(tip, 'key-you', 'for its length', d.adjusted, true);
        if (d.avg) row(tip, 'key-ref', `your average (${d.vsavg} to it)`, d.avg, false);
        row(tip, '', 'your MVP score', d.score, false);
      } else {
        row(tip, 'key-you', 'your score', d.score, true);
        if (d.mvp) row(tip, 'key-ref', `MVP score (${d.gap} to it)`, d.mvp, false);
      }
      row(tip, '', 'K / D / A', d.kda, false);
      if (d.rank) row(tip, d.rank === 'MVP' ? 'dot-mvp' : 'dot-key', 'Valve', d.rank, false);
      if (touch) {
        const open = document.createElement('a');
        open.className = 'tip-open';
        open.href = hit.getAttribute('href');
        open.textContent = 'Open match →';
        tip.append(open);
      } else {
        const hint = document.createElement('div');
        hint.className = 'muted tip-note'; // not tip-hint: the game tooltips' stylesheet hides that one
        hint.textContent = 'click for the match';
        tip.append(hint);
      }

      cross.setAttribute('x1', d.x);
      cross.setAttribute('x2', d.x);
      ring.setAttribute('cx', d.x);
      ring.setAttribute('cy', d.y);
      svg.classList.add('active');
      tip.hidden = false;
      if (getComputedStyle(tip).position === 'static') {
        tip.style.left = ''; // narrow screens: the box sits under the chart
        return;
      }
      // Beside the match, on its left in the right half, and never past the chart's edges.
      const px = Number(d.x) * svg.clientWidth / VIEW_W;
      const left = px > svg.clientWidth / 2 ? px - 14 - tip.offsetWidth : px + 14;
      tip.style.left = `${Math.max(0, Math.min(left, svg.clientWidth - tip.offsetWidth))}px`;
    }

    function hide() {
      shown = tapped = null;
      tip.hidden = true;
      svg.classList.remove('active');
    }

    svg.addEventListener('pointerdown', (e) => { touch = e.pointerType === 'touch'; });
    for (const hit of svg.querySelectorAll('.hit')) {
      hit.addEventListener('pointerenter', (e) => { if (e.pointerType !== 'touch') show(hit); });
      hit.addEventListener('focus', () => { if (!touch) show(hit); });
      hit.addEventListener('click', (e) => {
        if (!touch || tapped === hit) return;
        e.preventDefault();
        shown = null; // a mouse may have shown this match before: build the box again, with its link
        tapped = hit;
        show(hit);
      });
      // The native tooltip would double the custom one once script runs.
      hit.querySelector('title')?.remove();
    }
    svg.addEventListener('pointerleave', (e) => { if (e.pointerType !== 'touch') hide(); });
    svg.addEventListener('focusout', (e) => { if (!touch && !svg.contains(e.relatedTarget)) hide(); });
    // On click, not when the finger goes down: under the chart the box takes room in the page, so closing it
    // moves everything below up, and a tap there has to land on what the finger was on first.
    document.addEventListener('click', (e) => { if (tapped && !wrap.contains(e.target)) hide(); });
  }
})();
