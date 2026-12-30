// How the game lays out a build's categories in its shop, and a good layout for them. Only
// numbers, no page: `BuildLayout` in a browser, `require` in a test.
//
// A category is stored with a width and a height in the game's layout pixels. The numbers are the
// game's own (citadel_shop_mods_build*.css, citadel_shop_mod_view.css) and match what its
// "Compact" button writes into builds (tests/browser/layout.test.js checks that on real ones):
//   - an item is 76x114 with a margin of 3; a box adds 2 border and 4 padding on each side,
//     so n items side by side are 82n + 12 wide, and at least 100;
//   - the header is 31 high, plus 21 per further line of the name (16px bold) and 20 of the
//     description (15px), which gets what the name and the "Optional" label leave of the width;
//   - boxes have a margin of 5 and flow left to right, wrapping at 1065: the shop's 1200 less 20
//     margin, 75 for the tabs and 2x20 padding.
// Without a height the game makes a box as tall as its content, so nothing is ever cut off:
// layouts made here set none.
(() => {
  const ITEM_W = 82, ITEM_H = 120, FRAME = 12, HEADER = 31, MIN_WIDTH = 100, GAP = 10, ROW = 1065;
  const MAX_WIDTH = ROW - GAP;
  const NAME_FONT = "700 16px Barlow", LABEL_FONT = "700 12px Barlow", TEXT_FONT = "600 15px Barlow";
  const GAME_TITLES = { EarlyGame: "Early Game", MidGame: "Mid Game", LateGame: "Late Game", Early: "Early", Mid: "Mid", Late: "Late", Lane: "Lane" };

  /** A category's name as the game shows it: its own default names are stored as text keys. */
  const title = (name) => {
    const m = /^#Citadel_HeroBuilds_(\w+)$/.exec(name);
    return (m && GAME_TITLES[m[1]]) || name;
  };
  /** The width of a box with n items side by side. */
  const widthFor = (n) => Math.min(MAX_WIDTH, Math.max(MIN_WIDTH, FRAME + ITEM_W * n));
  /** How many items fit side by side in a width. */
  const columns = (width) => Math.max(1, Math.floor((width - FRAME + 0.5) / ITEM_W));
  const MAX_COLUMNS = columns(MAX_WIDTH);

  function wrap(text, width, measure, font) {
    const space = measure(" ", font);
    let lines = 0;
    for (const part of text.split("\n")) {
      lines += 1;
      let x = 0;
      for (const word of part.split(/\s+/).filter(Boolean)) {
        const w = measure(word, font);
        if (x && x + space + w > width) { lines += 1; x = 0; }
        x += (x ? space : 0) + w;
        // A word longer than the line breaks inside.
        while (x > width) { lines += 1; x -= width; }
      }
    }
    return lines;
  }
  /** The header's height for a box: { name, description, optional } at `width`. */
  function headerHeight(box, width, measure) {
    let left = width - 4;
    const name = title(box.name);
    const room = left - 16;
    const natural = measure(name, NAME_FONT);
    const nameLines = natural > room ? wrap(name, room, measure, NAME_FONT) : 1;
    left -= 16 + Math.min(natural, room);
    if (box.optional) left -= 10 + measure("OPTIONAL", LABEL_FONT);
    const text = box.description.trim();
    const textLines = text ? wrap(text, Math.max(8, left - 8), measure, TEXT_FONT) : 0;
    return Math.max(HEADER, 10 + 21 * nameLines, 8 + 20 * textLines);
  }
  /** A box's height when none is stored. `box.n`: its number of items. */
  const boxHeight = (box, width, measure) => FRAME + headerHeight(box, width, measure) + ITEM_H * Math.ceil(box.n / columns(width));

  /** Which boxes end up side by side: lists of indexes, one per line. */
  function lines(widths) {
    const out = [];
    let x = Infinity;
    widths.forEach((w, i) => {
      const outer = Math.min(w, MAX_WIDTH) + GAP;
      if (x + outer > ROW) { out.push([]); x = 0; }
      out.at(-1).push(i);
      x += outer;
    });
    return out;
  }

  /**
   * Widths for the boxes ({ name, description, optional, n }) in their order: little height in
   * all, boxes on a line with as many item rows as each other, headers of a few lines at most.
   * Every line but the last is filled, so that the game breaks the lines at the same places.
   */
  function arrange(boxes, measure) {
    const N = boxes.length;
    const cache = boxes.map(() => new Map());
    const header = (i, w) => {
      if (!cache[i].has(w)) cache[i].set(w, headerHeight(boxes[i], w, measure));
      return cache[i].get(w);
    };
    // What a header needs so that no word breaks inside and "Optional" isn't cut off.
    const least = boxes.map((b) => {
      const name = title(b.name);
      if (b.optional) return 31 + measure(name, NAME_FONT) + measure("OPTIONAL", LABEL_FONT);
      return 21 + Math.max(0, ...name.split(/\s+/).map((w) => measure(w, NAME_FONT)));
    });
    // The narrowest good width of box i when its items take `rows` rows.
    const fit = (i, rows) => {
      let c = Math.max(boxes[i].n ? 1 : 2, Math.ceil(boxes[i].n / rows));
      if (c > MAX_COLUMNS) return null;
      while (c < MAX_COLUMNS && header(i, widthFor(c)) > HEADER + 21) c += 1;
      return Math.min(MAX_WIDTH, Math.max(widthFor(c), Math.ceil(least[i])));
    };
    const best = [{ cost: 0 }];
    for (let end = 1; end <= N; end++) {
      best[end] = { cost: Infinity };
      for (let start = end - 1; start >= 0; start--) {
        for (let rows = 1; rows <= 6; rows++) {
          const widths = [];
          let used = 0, tallest = 0, items = 0, places = 0;
          for (let i = start; i < end; i++) {
            const w = fit(i, rows);
            if (w === null) { used = Infinity; break; }
            widths.push(w);
            used += w + GAP;
            tallest = Math.max(tallest, FRAME + header(i, w) + ITEM_H * Math.ceil(boxes[i].n / columns(w)));
            items += boxes[i].n;
            places += columns(w) * rows;
          }
          if (used > ROW) continue;
          const spare = end === N ? 0 : ROW - used;
          const cost = best[start].cost + tallest + spare * 0.15 + (places - items) * 8;
          if (cost < best[end].cost) best[end] = { cost, start, widths };
        }
      }
    }
    const out = [];
    for (let end = N; end > 0; end = best[end].start) {
      const { start, widths } = best[end];
      if (end < N) fill(widths, (k, w) => header(start + k, w));
      out.unshift(...widths);
    }
    return out;
  }
  /** Gives a line's spare width to the tallest headers first, then evenly by width. */
  function fill(widths, header) {
    let spare = ROW - 1 - widths.reduce((a, w) => a + w + GAP, 0);
    for (let going = true; going;) {
      going = false;
      const order = widths.map((_, k) => k).filter((k) => header(k, widths[k]) > HEADER).sort((a, b) => header(b, widths[b]) - header(a, widths[a]));
      for (const k of order) {
        const now = header(k, widths[k]);
        let add = 4;
        while (add <= spare && header(k, widths[k] + add) >= now) add += 4;
        if (add > spare) continue;
        widths[k] += add;
        spare -= add;
        going = true;
        break;
      }
    }
    const total = widths.reduce((a, w) => a + w, 0);
    let rest = spare;
    widths.forEach((w, k) => {
      const add = k === widths.length - 1 ? rest : Math.min(rest, Math.floor((spare * w) / total));
      widths[k] += add;
      rest -= add;
    });
  }

  const api = { ROW, GAP, MIN_WIDTH, MAX_WIDTH, MAX_COLUMNS, title, widthFor, columns, headerHeight, boxHeight, lines, arrange, FONTS: [NAME_FONT, LABEL_FONT, TEXT_FONT] };
  if (typeof module !== "undefined") module.exports = api;
  else window.BuildLayout = api;
})();
