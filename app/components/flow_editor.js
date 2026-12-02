// milp_energy system canvas: a dependency-free Streamlit (components.v2) widget.
//
// Python owns the model: it sends a `view` (blocks, edges, library, selection) and receives one
// `action` trigger per gesture that changes the model. Where each card sits, the zoom and the
// pan are purely visual: they live here and in localStorage, so moving a card never reruns the
// app and the layout survives a reload.

const SVG_NS = "http://www.w3.org/2000/svg";
const STATE_KEY = "__milpEnergyFlowEditor";
const STORE_PREFIX = "milp-energy:canvas:v1:";
const DRAG_THRESHOLD = 4;
const NODE_W = 132;
const NODE_H = 118;
const BUS_H = 86;
const CELL_W = 224; // a cell of the top level: wide card with name, subtitle and status
const CELL_H = 92;
const PORT_H = 44; // a port: pill on the border of a cell level, towards another cell
const SLOT_GAP = 104; // horizontal room between the columns of the automatic layout
const CELL_SLOT_GAP = 144; // same at the top level: room for two section boxes and the links
const SECTION_PAD = 16; // room between a section box and its cards (sides and bottom)
const SECTION_TITLE = 34; // height of the band that holds the section name, above the cards
const SUB_GAP = 18;
const ROW_GAP = 26;
const MAX_ROWS = 12; // taller columns of the automatic layout are split
const GRID = 8;
const MIN_ZOOM = 0.15;
const MAX_ZOOM = 2;
const FIT_MARGIN = 36;
const MAX_FIT_ZOOM = 1.1;
const ARROW_LEN = 9;
const ARROW_HALF_WIDTH = 4.5;
const PORT_REACH = 13; // distance (canvas px) within which a drop counts as «on this port»
const AUTO_PAN_MARGIN = 32;
const AUTO_PAN_STEP = 12;
const PENDING_TTL = 10 * 60 * 1000;
const MUTED = "#898781";
const SUPPLY_KINDS = new Set(["grid_import", "commodity", "renewable"]);
const LOAD_KINDS = new Set(["demand", "grid_export"]);
const CARRIER_SHAPES = {
  electricity: "circle",
  heat_lt: "square",
  natural_gas: "triangle",
  cold: "diamond",
};

/** True for the level of one cell (`cell:<key>`), not the top level nor the flat diagram. */
function isCellLevel(level) {
  return typeof level === "string" && level.startsWith("cell:");
}

function makeNonce() {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return Math.random().toString(36).slice(2) + Date.now().toString(36);
}

function h(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}

function s(tag, attrs) {
  const node = document.createElementNS(SVG_NS, tag);
  if (attrs) {
    for (const [name, value] of Object.entries(attrs)) node.setAttribute(name, String(value));
  }
  return node;
}

function asArray(value) {
  return Array.isArray(value) ? value : [];
}

function asObject(value) {
  return value && typeof value === "object" && !Array.isArray(value) ? value : {};
}

const text = (value, fallback) => (value != null ? String(value) : fallback);
const clamp = (value, lo, hi) => Math.min(hi, Math.max(lo, value));
const snap = (value) => Math.round(value / GRID) * GRID;
const isPoint = (p) => p != null && Number.isFinite(p.x) && Number.isFinite(p.y);

function normaliseView(data) {
  const raw = asObject(data);
  const seen = new Set();
  const blocks = [];
  for (const b of asArray(raw.blocks)) {
    if (!b || typeof b.id !== "string" || seen.has(b.id)) continue;
    seen.add(b.id);
    const kind = text(b.kind, "");
    // Cells and ports only navigate (op "enter"): never connected, merged or deleted by hand.
    const nav = kind === "cell" || kind === "port";
    blocks.push({
      id: b.id,
      column: text(b.column, "tech"),
      label: text(b.label, b.id),
      subtitle: text(b.subtitle, ""),
      statusText: text(b.status_text, ""),
      color: typeof b.color === "string" && b.color ? b.color : null,
      ok: b.ok !== false,
      problems: asArray(b.problems).map(String),
      kind,
      nav,
      isBus: b.column === "bus" && !nav,
      carrier: text(b.carrier, ""),
      icon: text(b.icon, ""),
      ports: asArray(b.ports).map((p) => ({ side: text(p.side, "both"), carrier: text(p.carrier, "") })),
      group: b.group === true,
      members: asArray(b.members).map(String),
      locked: b.locked === true || nav,
      // fixed: its connections are not edited by hand (cells, ports, managed equipment)
      fixed: b.fixed === true || nav,
    });
  }
  const edges = asArray(raw.edges)
    .filter((e) => e && seen.has(e.source) && seen.has(e.target))
    .map((e) => ({
      source: e.source,
      target: e.target,
      bidirectional: e.bidirectional === true,
      // A shared bus between cells, not an energy flow: no arrowheads, facing sides.
      undirected: e.undirected === true,
      color: typeof e.color === "string" && e.color ? e.color : MUTED,
      carrier: text(e.carrier, ""),
    }));
  const library = asArray(raw.library)
    .filter((p) => p && typeof p.preset === "string")
    .map((p) => ({
      preset: p.preset,
      label: text(p.label, p.preset),
      group: text(p.group, ""),
      column: text(p.column, "tech"),
      carrier: text(p.carrier, ""),
      icon: text(p.icon, ""),
    }));
  const columns = asArray(raw.columns)
    .filter((c) => c && typeof c.id === "string")
    .map((c) => ({ id: c.id, label: text(c.label, c.id) }));
  return {
    blocks,
    edges,
    library,
    columns,
    // "top" (the cells), "cell:<key>" (one cell), or null for the flat diagram of the whole
    // system. Cell levels are prefixed so an entity whose id is "top" stays a cell level.
    level: typeof raw.level === "string" && raw.level ? raw.level : null,
    carriers: asObject(raw.carriers),
    icons: asObject(raw.icons),
    storageKey: text(raw.storage_key, "default"),
    selected: typeof raw.selected === "string" && seen.has(raw.selected) ? raw.selected : null,
    dark: raw.dark === true,
    height: Number.isFinite(raw.height) && raw.height > 200 ? raw.height : 720,
  };
}

// ------------------------------------------------------------------ persistence
function readStore(key) {
  try {
    const value = JSON.parse(window.localStorage.getItem(STORE_PREFIX + key));
    return value && typeof value === "object" ? value : null;
  } catch (_err) {
    return null; // storage blocked: the layout then lasts as long as the page
  }
}

function writeStore(key, value) {
  try {
    window.localStorage.setItem(STORE_PREFIX + key, JSON.stringify(value));
  } catch (_err) {
    /* storage blocked or full: keep the in-memory copy */
  }
}

// ------------------------------------------------------------- automatic layout
function heightOf(b) {
  if (b.kind === "cell") return CELL_H;
  if (b.kind === "port") return PORT_H;
  return b.isBus ? BUS_H : NODE_H;
}

const widthOf = (b) => (b.kind === "cell" ? CELL_W : NODE_W);

/** Column of a block, following the energy: supplies, input buses, conversion, output buses, loads. */
function slotOf(b) {
  if (b.isBus) return b.carrier === "heat_lt" || b.carrier === "cold" ? 3 : 1;
  if (SUPPLY_KINDS.has(b.kind)) return 0;
  if (LOAD_KINDS.has(b.kind)) return 4;
  return 2;
}

/**
 * Columns of the automatic layout. The top level puts one column per section (the order of
 * `columns`); a cell level puts the ports that bring energy in on the left border and the
 * ports that take it out on the right one.
 */
function slotting(blocks, edges, columns) {
  if (blocks.some((b) => b.kind === "cell")) {
    const order = columns.map((c) => c.id);
    for (const b of blocks) if (!order.includes(b.column)) order.push(b.column);
    const forward = order.map((_, i) => i);
    const sweeps = [forward, forward.slice().reverse(), forward];
    const count = Math.max(1, order.length);
    return { count, slot: (b) => order.indexOf(b.column), sweeps, gap: CELL_SLOT_GAP };
  }
  const sources = new Set(edges.map((e) => e.source));
  const slot = (b) => (b.kind === "port" ? (sources.has(b.id) ? 0 : 4) : slotOf(b));
  return { count: 5, slot, sweeps: [[1, 2, 3, 4, 0], [3, 2, 1, 0, 4], [1, 0, 2, 3, 4]], gap: SLOT_GAP };
}

function autoLayout(blocks, edges, columns) {
  const layout = slotting(blocks, edges, columns || []);
  const slots = Array.from({ length: layout.count }, () => []);
  for (const b of blocks) slots[layout.slot(b)].push(b);
  const neighbours = new Map(blocks.map((b) => [b.id, []]));
  for (const e of edges) {
    neighbours.get(e.source).push(e.target);
    neighbours.get(e.target).push(e.source);
  }
  // Barycentre sweeps: order each column by where its neighbours are, to untangle the links.
  const rank = new Map();
  const index = (list) => list.forEach((b, i) => rank.set(b.id, (i + 0.5) / list.length));
  slots.forEach(index);
  for (const order of layout.sweeps) {
    for (const k of order) {
      const key = (b) => {
        const near = neighbours.get(b.id).map((id) => rank.get(id)).filter((v) => v !== undefined);
        return near.length ? near.reduce((a, v) => a + v, 0) / near.length : 2;
      };
      slots[k] = slots[k].map((b) => [key(b), b]).sort((p, q) => p[0] - q[0]).map((p) => p[1]);
      index(slots[k]);
    }
  }
  const columnHeight = (list) => list.reduce((a, b) => a + heightOf(b) + ROW_GAP, -ROW_GAP);
  const chunked = slots.map((list) => {
    const count = Math.max(1, Math.ceil(list.length / MAX_ROWS));
    const size = Math.max(1, Math.ceil(list.length / count));
    return Array.from({ length: count }, (_, i) => list.slice(i * size, (i + 1) * size));
  });
  const tallest = Math.max(0, ...chunked.flat().map(columnHeight));
  const out = {};
  let x = 0;
  for (const chunks of chunked) {
    if (chunks.flat().length === 0 && layout.gap === CELL_SLOT_GAP) continue; // no empty boxes
    const width = Math.max(NODE_W, ...chunks.flat().map(widthOf));
    chunks.forEach((chunk, i) => {
      let y = (tallest - columnHeight(chunk)) / 2;
      for (const b of chunk) {
        out[b.id] = { x: snap(x + i * (width + SUB_GAP)), y: snap(y) };
        y += heightOf(b) + ROW_GAP;
      }
    });
    x += chunks.length * (width + SUB_GAP) - SUB_GAP + layout.gap;
  }
  return out;
}

/** Positions of every block: kept ones as they are, new ones in the first free place. */
function placeBlocks(view, store) {
  const auto = autoLayout(view.blocks, view.edges, view.columns);
  const kept = asObject(store.positions);
  const present = Array.isArray(store.present) ? new Set(store.present) : null;
  const added = present ? view.blocks.filter((b) => !present.has(b.id)).map((b) => b.id) : [];
  const positions = {};
  let pending = store.pending;
  if (pending && !(isPoint(pending) && Date.now() - pending.at < PENDING_TTL)) pending = null;
  if (pending && added.length > 0) {
    positions[added[0]] = { x: pending.x, y: pending.y };
    pending = null;
  }
  for (const b of view.blocks) {
    if (!positions[b.id] && isPoint(kept[b.id])) positions[b.id] = { x: kept[b.id].x, y: kept[b.id].y };
  }
  const anyKept = Object.keys(positions).length > 0;
  for (const b of view.blocks) {
    if (positions[b.id]) continue;
    const spot = { x: auto[b.id].x, y: auto[b.id].y };
    if (anyKept) {
      const hits = () =>
        view.blocks.some((o) => {
          const p = positions[o.id];
          return (
            p &&
            spot.x < p.x + widthOf(o) &&
            p.x < spot.x + widthOf(b) &&
            spot.y < p.y + heightOf(o) &&
            p.y < spot.y + heightOf(b)
          );
        });
      while (hits()) spot.y += GRID * 2;
    }
    positions[b.id] = spot;
  }
  return { positions, pending, added };
}

// ----------------------------------------------------------------------- glyphs
/** Shape of a vector (besides its colour): circle, square, triangle or diamond. */
function glyph(carrier, color, size, filled) {
  const svg = s("svg", { class: "fe-glyph", viewBox: "0 0 14 14", width: size, height: size });
  const shape = CARRIER_SHAPES[carrier] || "circle";
  let node;
  if (shape === "square") node = s("rect", { x: 2, y: 2, width: 10, height: 10, rx: 1 });
  else if (shape === "triangle") node = s("path", { d: "M7 1.5 L13 12 L1 12 Z" });
  else if (shape === "diamond") node = s("path", { d: "M7 0.8 L13.2 7 L7 13.2 L0.8 7 Z" });
  else node = s("circle", { cx: 7, cy: 7, r: 5.2 });
  node.setAttribute("stroke", color);
  node.setAttribute("stroke-width", "2.2");
  node.setAttribute("stroke-linejoin", "round");
  node.style.fill = filled ? color : "var(--fe-block-bg)";
  svg.appendChild(node);
  svg.dataset.shape = shape;
  return svg;
}

/** Connection points of a block with their offset inside its card. */
function portsOf(b) {
  const height = heightOf(b);
  const out = [];
  const bySide = { left: [], right: [] };
  for (const p of b.ports) {
    if (p.side === "in" || p.side === "both") bySide.left.push(p);
    if (p.side === "out" || p.side === "both") bySide.right.push(p);
  }
  for (const [edge, list] of Object.entries(bySide)) {
    list.forEach((p, i) => {
      out.push({
        side: p.side,
        carrier: p.carrier,
        edge,
        dx: edge === "left" ? 0 : widthOf(b),
        dy: (height * (i + 1)) / (list.length + 1),
      });
    });
  }
  return out;
}

export default function (component) {
  const { data, setTriggerValue, parentElement } = component;
  const host = parentElement;

  // Re-invocations on the same mount: dispose of the previous render first.
  const previous = host[STATE_KEY];
  const ui = previous ? previous.ui : { selectedEdge: null, stores: {} };
  if (previous && typeof previous.cleanup === "function") previous.cleanup();
  // Keep keyboard focus across re-renders so Delete works right after a click.
  const active = host.activeElement !== undefined ? host.activeElement : document.activeElement;
  const hadFocus = active instanceof Element && active.classList.contains("fe-root");
  for (const old of Array.from(host.querySelectorAll(".fe-root"))) old.remove();

  const view = normaliseView(data);
  const disposers = [];
  const listen = (target, type, handler, options) => {
    target.addEventListener(type, handler, options);
    disposers.push(() => target.removeEventListener(type, handler, options));
  };
  const emit = (payload) => {
    setTriggerValue("action", Object.assign({}, payload, { nonce: makeNonce() }));
  };

  const blockById = new Map(view.blocks.map((b) => [b.id, b]));
  const carrierColor = (carrier) => (view.carriers[carrier] || {}).color || MUTED;
  const carrierName = (carrier) => (view.carriers[carrier] || {}).label || "sin vector";
  const nameOf = (id) => (blockById.get(id) || { label: id }).label;
  const columnCount = (column) => view.blocks.filter((b) => b.column === column).length;
  // A link that touches a cell or a port is not deleted from the canvas.
  // Edges of cells, ports and managed equipment (fixed) are not edited here; the edges of
  // the demands generated from Consumos are (only the block itself is locked).
  const isFixed = (e) => blockById.get(e.source).fixed || blockById.get(e.target).fixed;
  if (ui.selectedEdge && !view.edges.some((e) => edgeKey(e.source, e.target) === ui.selectedEdge)) {
    ui.selectedEdge = null;
  }

  // ----------------------------------------------------------------- layout state
  // One layout per level: `<storage_key>/<level>`; without a level (the flat diagram) the key
  // is `<storage_key>` as before, so the positions saved until now keep working.
  const baseKey = view.storageKey;
  const baseProjectKey = baseKey.split("/").slice(0, -1).join("/") + "/*";
  const levelSuffix = view.level === null ? "" : "/" + view.level;
  const storageKey = baseKey + levelSuffix;
  const projectKey = baseProjectKey + levelSuffix;
  const store = readStore(storageKey) || ui.stores[storageKey] || {};
  if (!store.positions) {
    // A scenario without its own layout starts from the last one of its project; a cell
    // level, from where its blocks were in the flat diagram.
    const shared = readStore(projectKey);
    const fallbacks = isCellLevel(view.level) ? [readStore(baseKey), readStore(baseProjectKey)] : [];
    const found = [shared, ...fallbacks].find((saved) => saved && saved.positions);
    if (found) store.positions = Object.assign({}, found.positions);
  }
  const { positions, pending, added } = placeBlocks(view, store);
  store.positions = Object.assign({}, store.positions, positions);
  store.present = view.blocks.map((b) => b.id);
  store.pending = pending;
  const camera = Object.assign({ x: 0, y: 0, k: 1, manual: false }, asObject(store.view));

  function save() {
    if (view.blocks.length === 0) return;
    store.view = camera;
    ui.stores[storageKey] = store;
    writeStore(storageKey, store);
    writeStore(projectKey, { positions: store.positions });
  }

  // -------------------------------------------------------------------- DOM build
  const root = h("div", "fe-root" + (view.dark ? " fe-dark" : ""));
  root.tabIndex = 0;
  root.style.height = view.height + "px";

  function iconImage(name, className) {
    const img = h("img", className);
    img.alt = "";
    img.draggable = false;
    if (view.icons[name]) img.src = view.icons[name];
    return img;
  }

  const palette = h("div", "fe-palette");
  const groups = new Map();
  view.library.forEach((item, idx) => {
    let group = groups.get(item.group);
    if (!group) {
      group = h("div", "fe-group");
      if (item.group) group.appendChild(h("span", "fe-group-label", item.group));
      groups.set(item.group, group);
      palette.appendChild(group);
    }
    const btn = h("button", "fe-pal-btn");
    btn.type = "button";
    btn.dataset.idx = String(idx);
    btn.dataset.preset = item.preset;
    btn.appendChild(
      item.column === "bus"
        ? glyph(item.carrier, carrierColor(item.carrier), 14, false)
        : iconImage(item.icon, "fe-pal-icon")
    );
    btn.appendChild(h("span", "", item.label));
    btn.title = "Añadir «" + item.label + "»: clic o arrastrar al lienzo";
    group.appendChild(btn);
  });
  if (view.library.length > 0) root.appendChild(palette);

  const viewport = h("div", "fe-viewport");
  const world = h("div", "fe-world");
  const svg = s("svg", { class: "fe-edges", width: 1, height: 1 });
  const edgeLayer = s("g", { class: "fe-edge-layer" });
  const rubberLayer = s("g", { class: "fe-rubber-layer" });
  svg.appendChild(edgeLayer);
  svg.appendChild(rubberLayer);
  world.appendChild(svg);

  const blockEls = new Map();
  for (const b of view.blocks) {
    const look = b.kind === "cell" ? "fe-cell" : b.kind === "port" ? "fe-port" : b.isBus ? "fe-bus" : "fe-box";
    const blk = h("div", "fe-block " + look);
    blk.dataset.id = b.id;
    if (b.kind) blk.dataset.kind = b.kind;
    blk.style.width = widthOf(b) + "px";
    blk.style.height = heightOf(b) + "px";
    if (!b.ok && b.kind !== "cell") blk.classList.add("fe-bad");
    if (b.id === view.selected) blk.classList.add("fe-selected");
    let tip = b.subtitle ? b.label + "\n" + b.subtitle : b.label;
    if (b.kind === "cell") {
      blk.appendChild(h("div", "fe-label", b.label));
      // The state goes on its own line (icon + text), so it is never cut off with the subtitle.
      const status = b.statusText || (b.ok ? "completa" : "con problemas");
      const tail = " · " + status;
      const sub = b.statusText && b.subtitle.endsWith(tail) ? b.subtitle.slice(0, -tail.length) : b.subtitle;
      if (sub && sub !== status) blk.appendChild(h("div", "fe-cell-sub", sub));
      const line = h("div", "fe-cell-status " + (b.ok ? "fe-cell-ok" : "fe-cell-bad"));
      // Shape, not only colour: a tick when complete, an exclamation mark with problems.
      const icon = h("span", "fe-cell-icon", b.ok ? "✓" : "!");
      icon.setAttribute("aria-hidden", "true");
      line.appendChild(icon);
      line.appendChild(h("span", "", status.charAt(0).toUpperCase() + status.slice(1)));
      line.title = b.ok ? "Completa" : b.problems.length ? b.problems.join("\n") : "Con problemas";
      blk.appendChild(line);
      if (!b.ok) blk.classList.add("fe-cell-problems");
      if (!b.ok) tip += "\n\nProblemas:\n" + (b.problems.length ? b.problems.join("\n") : "Con problemas");
      tip += "\nClic: entrar en la celda";
    } else if (b.kind === "port") {
      const color = b.color || carrierColor(b.carrier);
      blk.style.setProperty("--fe-accent", color);
      blk.appendChild(glyph(b.carrier, color, 16, true));
      blk.appendChild(h("div", "fe-label", b.label));
      tip += "\nConexión con otra celda · clic: seguirla";
    } else if (b.isBus) {
      const color = b.color || MUTED;
      blk.style.setProperty("--fe-accent", color);
      blk.appendChild(glyph(b.carrier, color, 24, false));
      blk.appendChild(h("div", "fe-label", b.label));
      if (b.group) {
        blk.classList.add("fe-group-bus");
        tip += "\nAgrupa: " + b.members.join(", ") + "\nClic derecho: disolver la agrupación";
      } else {
        tip += "\nSuéltalo sobre otro bus del mismo vector para fusionarlos";
      }
    } else {
      if (b.icon) {
        blk.dataset.icon = b.icon;
        blk.appendChild(iconImage(b.icon, "fe-icon"));
      }
      blk.appendChild(h("div", "fe-label", b.label));
    }
    blk.title = tip;
    if (!b.ok && b.kind !== "cell") {
      const badge = h("span", "fe-badge", "!");
      badge.title = b.problems.length ? b.problems.join("\n") : "Bloque incompleto";
      blk.appendChild(badge);
    }
    if (!b.locked) {
      const del = h("button", "fe-del", "×");
      del.type = "button";
      del.title = b.group ? "Disolver «" + b.label + "»" : "Eliminar «" + b.label + "»";
      blk.appendChild(del);
    }
    // Cells, ports and managed equipment keep their ports only to anchor the edges: no handle.
    if (!b.fixed) portsOf(b).forEach((port, i) => {
      const handle = h("span", "fe-handle fe-handle-" + (port.edge === "left" ? "l" : "r"));
      handle.dataset.index = String(i);
      handle.dataset.side = port.side;
      handle.dataset.carrier = port.carrier;
      handle.style.top = port.dy + "px";
      const way = port.side === "in" ? "entrada" : port.side === "out" ? "salida" : "entrada y salida";
      handle.title = "Puerto de " + way + " (" + carrierName(port.carrier) + "): arrastra para conectar";
      handle.appendChild(glyph(port.carrier, carrierColor(port.carrier), 14, false));
      blk.appendChild(handle);
    });
    world.appendChild(blk);
    blockEls.set(b.id, blk);
  }
  // The top level draws its sections as dashed boxes around the cells of each column, titled
  // with the section name. They sit in the world layer behind the links and the cards, follow
  // the camera, and grow to the bounding box of their cards when one is dragged away (a card
  // never changes section by moving). They ignore the pointer.
  const sectionBoxes = [];
  if (view.level === "top") {
    for (const c of view.columns) {
      const members = view.blocks.filter((b) => b.column === c.id);
      if (members.length === 0) continue;
      const el = h("div", "fe-section");
      el.appendChild(h("div", "fe-section-title", c.label));
      world.insertBefore(el, svg);
      sectionBoxes.push({ el, members, box: null });
    }
  }
  viewport.appendChild(world);

  if (view.blocks.length === 0) {
    const empty = view.library.length > 0 ? "Arrastra aquí un bloque de la paleta" : "No hay bloques en este nivel";
    viewport.appendChild(h("div", "fe-empty", empty));
  }

  const tools = h("div", "fe-tools");
  const toolButton = (name, label, title) => {
    const btn = h("button", "fe-tool", label);
    btn.type = "button";
    btn.dataset.tool = name;
    btn.title = title;
    tools.appendChild(btn);
    return btn;
  };
  toolButton("out", "−", "Alejar (Ctrl + rueda)");
  const zoomLabel = h("span", "fe-zoom");
  tools.appendChild(zoomLabel);
  toolButton("in", "+", "Acercar (Ctrl + rueda)");
  toolButton("fit", "Ajustar a la vista", "Ver el diagrama entero");
  const arrange = toolButton("arrange", "Reorganizar", "Colocar los bloques automáticamente");
  viewport.appendChild(tools);

  const legend = h("div", "fe-legend");
  const used = new Set([...view.blocks.map((b) => b.carrier), ...view.edges.map((e) => e.carrier)]);
  for (const [carrier, info] of Object.entries(view.carriers)) {
    if (!used.has(carrier)) continue;
    const item = h("span", "fe-legend-item");
    item.appendChild(glyph(carrier, info.color, 12, true));
    item.appendChild(h("span", "", info.label));
    legend.appendChild(item);
  }
  viewport.appendChild(legend);
  const inside = isCellLevel(view.level);
  const hint =
    (view.level === "top" ? "Clic en una celda para entrar · " : "") +
    "Arrastra el fondo para desplazarte · Ctrl + rueda: zoom" +
    (inside ? " · Esc: volver" : "");
  viewport.appendChild(h("div", "fe-hint", hint));
  root.appendChild(viewport);
  host.appendChild(root);
  if (hadFocus) {
    try {
      root.focus({ preventScroll: true });
    } catch (_err) {
      root.focus();
    }
  }

  // --------------------------------------------------------------------- geometry
  function placeElement(id) {
    const el = blockEls.get(id);
    el.style.left = positions[id].x + "px";
    el.style.top = positions[id].y + "px";
  }
  for (const id of blockEls.keys()) placeElement(id);

  /** Fit each section box to the bounding box of its cards, plus its padding and title band. */
  function placeSections() {
    for (const section of sectionBoxes) {
      const { el, members } = section;
      const x0 = Math.min(...members.map((b) => positions[b.id].x)) - SECTION_PAD;
      const y0 = Math.min(...members.map((b) => positions[b.id].y)) - SECTION_TITLE;
      const x1 = Math.max(...members.map((b) => positions[b.id].x + widthOf(b))) + SECTION_PAD;
      const y1 = Math.max(...members.map((b) => positions[b.id].y + heightOf(b))) + SECTION_PAD;
      section.box = { x0, y0, x1, y1 };
      el.style.left = x0 + "px";
      el.style.top = y0 + "px";
      el.style.width = x1 - x0 + "px";
      el.style.height = y1 - y0 + "px";
    }
  }

  function portPoint(id, port) {
    return { x: positions[id].x + port.dx, y: positions[id].y + port.dy };
  }

  /** The port of `id` on side `edge` ("left" | "right"), preferring the vector `carrier`. */
  function anchor(id, edge, carrier) {
    const b = blockById.get(id);
    const ports = portsOf(b).filter((p) => p.edge === edge);
    const port = ports.find((p) => p.carrier === carrier) || ports[0];
    if (port) return portPoint(id, port);
    return portPoint(id, { dx: edge === "left" ? 0 : widthOf(b), dy: heightOf(b) / 2 });
  }

  /** Centre x of a block (to tell which of its sides faces another block). */
  const centreX = (id) => positions[id].x + widthOf(blockById.get(id)) / 2;

  /**
   * Sides and anchor points of the undirected links (cell to cell). Each end sits on the side
   * that faces the other block; on one side, the links are spread by where the other block
   * is (top to bottom), and the vectors shared with the same block are ~UNDIRECTED_GAP apart,
   * centred, so that every colour stays visible.
   */
  const UNDIRECTED_GAP = 6;
  function undirectedAnchors() {
    const out = new Map();
    const ends = new Map(); // "<block>|<side>" -> [{ edge, other }]
    view.edges.forEach((e, i) => {
      if (!e.undirected) return;
      const dx = centreX(e.target) - centreX(e.source);
      const near = Math.abs(dx) < Math.min(widthOf(blockById.get(e.source)), widthOf(blockById.get(e.target))) / 2;
      // Same column: both ends on the right, a short loop beside the column.
      const sSide = near || dx > 0 ? "right" : "left";
      const tSide = near || dx < 0 ? "right" : "left";
      out.set(i, { sSide, tSide });
      for (const [id, side, other, which] of [
        [e.source, sSide, e.target, "from"],
        [e.target, tSide, e.source, "to"],
      ]) {
        const key = id + "|" + side;
        if (!ends.has(key)) ends.set(key, []);
        ends.get(key).push({ i, other, which, carrier: e.carrier });
      }
    });
    for (const [key, list] of ends) {
      const [id, side] = [key.slice(0, key.lastIndexOf("|")), key.slice(key.lastIndexOf("|") + 1)];
      const b = blockById.get(id);
      const others = [...new Set(list.map((x) => x.other))].sort(
        (a, c) => positions[a].y - positions[c].y || centreX(a) - centreX(c)
      );
      others.forEach((other, gi) => {
        const pair = list.filter((x) => x.other === other).sort((a, c) => a.carrier.localeCompare(c.carrier));
        const base = (heightOf(b) * (gi + 1)) / (others.length + 1);
        pair.forEach((x, j) => {
          const dy = base + (j - (pair.length - 1) / 2) * UNDIRECTED_GAP;
          out.get(x.i)[x.which] = { x: positions[id].x + (side === "right" ? widthOf(b) : 0), y: positions[id].y + dy };
        });
      });
    }
    return out;
  }

  function drawEdges() {
    while (edgeLayer.firstChild) edgeLayer.removeChild(edgeLayer.firstChild);
    const loose = undirectedAnchors();
    view.edges.forEach((e, i) => {
      let sSide = "right";
      let tSide = "left";
      let from;
      let to;
      if (e.undirected) {
        ({ sSide, tSide, from, to } = loose.get(i));
      } else {
        if (e.bidirectional && positions[e.target].x < positions[e.source].x) {
          sSide = "left"; // a storage left of its bus connects on the facing sides
          tSide = "right";
        }
        from = anchor(e.source, sSide, e.carrier);
        to = anchor(e.target, tSide, e.carrier);
      }
      const d0 = sSide === "right" ? 1 : -1;
      const d1 = tSide === "right" ? 1 : -1;
      // Room for the handles and the arrowheads; an undirected link touches the cards.
      const gap = e.undirected ? 0 : 7;
      const x0 = from.x + d0 * gap;
      const x1 = to.x + d1 * gap;
      const sx = e.bidirectional && !e.undirected ? x0 + d0 * ARROW_LEN : x0;
      const ex = e.undirected ? x1 : x1 + d1 * ARROW_LEN;
      const c = clamp(Math.abs(ex - sx) * 0.5, 40, 180);
      const p1x = sx + d0 * c;
      const p2x = ex + d1 * c;
      const d = `M ${sx} ${from.y} C ${p1x} ${from.y}, ${p2x} ${to.y}, ${ex} ${to.y}`;
      const key = edgeKey(e.source, e.target);

      const group = s("g", { class: "fe-edge" + (ui.selectedEdge === key ? " fe-edge-sel" : "") });
      group.dataset.source = e.source;
      group.dataset.target = e.target;
      group.dataset.carrier = e.carrier;
      group.appendChild(s("path", { class: "fe-edge-line", d, stroke: e.color }));
      const arrow = (tipX, tipY, dir) =>
        s("polygon", {
          class: "fe-edge-arrow",
          points: `${tipX},${tipY} ${tipX + dir * ARROW_LEN},${tipY - ARROW_HALF_WIDTH} ${tipX + dir * ARROW_LEN},${tipY + ARROW_HALF_WIDTH}`,
          fill: e.color,
        });
      if (!e.undirected) {
        group.appendChild(arrow(x1, to.y, d1));
        if (e.bidirectional) group.appendChild(arrow(x0, from.y, d0));
      }
      group.appendChild(s("path", { class: "fe-edge-hit", d }));

      if (isFixed(e)) {
        edgeLayer.appendChild(group);
        return;
      }
      // Midpoint of the cubic bezier (t = 0.5) for the delete button.
      const mx = (sx + 3 * p1x + 3 * p2x + ex) / 8;
      const my = (from.y + to.y) / 2;
      const x = s("g", { class: "fe-edge-x", transform: `translate(${mx} ${my})` });
      const title = s("title");
      title.textContent = "Eliminar conexión " + nameOf(e.source) + " → " + nameOf(e.target);
      x.appendChild(title);
      x.appendChild(s("circle", { r: 8 }));
      x.appendChild(s("path", { d: "M -3.5 -3.5 L 3.5 3.5 M 3.5 -3.5 L -3.5 3.5" }));
      group.appendChild(x);
      edgeLayer.appendChild(group);
    });
    placeSections(); // every redraw follows a move of the cards: the section boxes follow too
  }
  drawEdges();

  // ----------------------------------------------------------------------- camera
  function applyCamera() {
    world.style.transform = `translate(${camera.x}px, ${camera.y}px) scale(${camera.k})`;
    viewport.style.backgroundPosition = `${camera.x}px ${camera.y}px`;
    viewport.style.backgroundSize = `${24 * camera.k}px ${24 * camera.k}px`;
    zoomLabel.textContent = Math.round(camera.k * 100) + " %";
  }

  /** Room left for the diagram: the viewport minus the toolbar strip at the top. */
  function room() {
    return { width: viewport.clientWidth, height: viewport.clientHeight, top: 40, bottom: 24 };
  }

  function fit() {
    const { width, height, top, bottom } = room();
    if (!width || !height || view.blocks.length === 0) return false;
    let x0 = Infinity;
    let y0 = Infinity;
    let x1 = -Infinity;
    let y1 = -Infinity;
    for (const b of view.blocks) {
      const p = positions[b.id];
      x0 = Math.min(x0, p.x);
      y0 = Math.min(y0, p.y);
      x1 = Math.max(x1, p.x + widthOf(b));
      y1 = Math.max(y1, p.y + heightOf(b));
    }
    for (const { box } of sectionBoxes) {
      if (!box) continue; // keep the section boxes and their titles in sight
      x0 = Math.min(x0, box.x0);
      y0 = Math.min(y0, box.y0);
      x1 = Math.max(x1, box.x1);
      y1 = Math.max(y1, box.y1);
    }
    const usable = height - top - bottom;
    camera.k = clamp(
      Math.min((width - 2 * FIT_MARGIN) / (x1 - x0), usable / (y1 - y0)),
      MIN_ZOOM,
      MAX_FIT_ZOOM
    );
    camera.x = (width - (x1 - x0) * camera.k) / 2 - x0 * camera.k;
    camera.y = top + (usable - (y1 - y0) * camera.k) / 2 - y0 * camera.k;
    applyCamera();
    return true;
  }

  function isVisible(id) {
    const { width, height } = room();
    const b = blockById.get(id);
    const x = positions[id].x * camera.k + camera.x;
    const y = positions[id].y * camera.k + camera.y;
    return x >= 0 && y >= 0 && x + widthOf(b) * camera.k <= width && y + heightOf(b) * camera.k <= height;
  }

  function zoomAt(factor, clientX, clientY) {
    const rect = viewport.getBoundingClientRect();
    const px = clientX === undefined ? rect.width / 2 : clientX - rect.left;
    const py = clientY === undefined ? rect.height / 2 : clientY - rect.top;
    const k = clamp(camera.k * factor, MIN_ZOOM, MAX_ZOOM);
    camera.x = px - ((px - camera.x) / camera.k) * k;
    camera.y = py - ((py - camera.y) / camera.k) * k;
    camera.k = k;
    camera.manual = true;
    applyCamera();
    save();
  }

  // Until the user moves something, the view follows the diagram; a hidden tab has no size yet.
  let settled = false;
  function settleCamera() {
    if (settled || !viewport.clientWidth || !viewport.clientHeight) return;
    settled = true;
    if (!camera.manual || added.some((id) => !isVisible(id))) fit();
    else applyCamera();
    save();
  }
  applyCamera();
  settleCamera();
  let resizeObserver = null;
  if (typeof ResizeObserver !== "undefined") {
    resizeObserver = new ResizeObserver(() => {
      if (!settled) settleCamera();
      else if (!camera.manual) fit();
    });
    resizeObserver.observe(viewport);
  }

  const toWorld = (clientX, clientY) => {
    const rect = viewport.getBoundingClientRect();
    return {
      x: (clientX - rect.left - camera.x) / camera.k,
      y: (clientY - rect.top - camera.y) / camera.k,
    };
  };

  const inViewport = (x, y) => contains(viewport.getBoundingClientRect(), x, y);

  // ------------------------------------------------------------------ hit testing
  /** Topmost block under a client point, and its port when the point is on one. */
  function hit(clientX, clientY, excludeId) {
    if (!inViewport(clientX, clientY)) return null;
    const p = toWorld(clientX, clientY);
    for (let i = view.blocks.length - 1; i >= 0; i -= 1) {
      const b = view.blocks[i];
      if (b.id === excludeId) continue;
      const port = portsOf(b).find((candidate) => {
        const q = portPoint(b.id, candidate);
        return Math.hypot(q.x - p.x, q.y - p.y) <= PORT_REACH;
      });
      const at = positions[b.id];
      if (port || (p.x >= at.x && p.x <= at.x + widthOf(b) && p.y >= at.y && p.y <= at.y + heightOf(b))) {
        return { id: b.id, side: port ? port.side : null };
      }
    }
    return null;
  }

  // A bus dropped on the middle of another bus of its vector merges them.
  function mergeTarget(id, clientX, clientY) {
    const mine = blockById.get(id);
    if (!mine.isBus || !inViewport(clientX, clientY)) return null;
    const p = toWorld(clientX, clientY);
    for (const b of view.blocks) {
      if (b.id === id || !b.isBus || b.carrier !== mine.carrier) continue;
      const at = positions[b.id];
      const inner = BUS_H * 0.2;
      if (p.x >= at.x + 16 && p.x <= at.x + NODE_W - 16 && p.y >= at.y + inner && p.y <= at.y + BUS_H - inner) {
        return b.id;
      }
    }
    return null;
  }

  /**
   * Direction of a link drawn from `from` to `to`. Between a bus and a technology the energy
   * direction follows the technology and the vectors, not the way the line was drawn.
   */
  function connection(from, to) {
    const a = blockById.get(from.id);
    const b = blockById.get(to.id);
    if (a.fixed || b.fixed) return null; // cells, ports and managed equipment: not by hand
    if (a.isBus === b.isBus) {
      if (a.isBus || a.column === b.column) return null;
      return { source: a.id, target: b.id, ok: false }; // Python explains why not
    }
    const bus = a.isBus ? a : b;
    const tech = a.isBus ? b : a;
    const techSide = a.isBus ? to.side : from.side;
    const busSide = a.isBus ? from.side : to.side;
    const known = tech.ports.filter((p) => p.carrier);
    const ok = known.length < tech.ports.length || known.some((p) => p.carrier === bus.carrier);
    let intoTech;
    if (SUPPLY_KINDS.has(tech.kind)) intoTech = false;
    else if (LOAD_KINDS.has(tech.kind) || tech.kind === "storage") intoTech = true;
    else {
      const sides = new Set(tech.ports.filter((p) => p.carrier === bus.carrier).map((p) => p.side));
      if (sides.size === 1) intoTech = sides.has("in");
      else if (techSide) intoTech = techSide === "in";
      else intoTech = busSide !== "in";
    }
    return intoTech
      ? { source: bus.id, target: tech.id, ok }
      : { source: tech.id, target: bus.id, ok };
  }

  function markTarget(id, ok) {
    for (const [bid, node] of blockEls) {
      node.classList.toggle("fe-target-ok", bid === id && ok);
      node.classList.toggle("fe-target-bad", bid === id && !ok);
    }
    root.classList.toggle("fe-not-allowed", id !== null && !ok);
  }

  function setRubber(from, to) {
    while (rubberLayer.firstChild) rubberLayer.removeChild(rubberLayer.firstChild);
    const dir = from.edge === "left" ? -1 : 1;
    const c = Math.max(30, Math.abs(to.x - from.x) * 0.4);
    const d = `M ${from.x} ${from.y} C ${from.x + dir * c} ${from.y}, ${to.x - dir * c} ${to.y}, ${to.x} ${to.y}`;
    rubberLayer.appendChild(s("path", { class: "fe-rubber", d }));
  }

  function clearRubber() {
    while (rubberLayer.firstChild) rubberLayer.removeChild(rubberLayer.firstChild);
  }

  function selectEdge(key) {
    ui.selectedEdge = key;
    for (const node of Array.from(edgeLayer.querySelectorAll(".fe-edge"))) {
      node.classList.toggle("fe-edge-sel", edgeKey(node.dataset.source, node.dataset.target) === key);
    }
  }

  // --------------------------------------------------------------------- gestures
  let gesture = null;
  let ghost = null;

  function removeGhost() {
    if (ghost) {
      ghost.remove();
      ghost = null;
    }
  }

  function resetVisuals() {
    removeGhost();
    clearRubber();
    markTarget(null, true);
    viewport.classList.remove("fe-drop-ok");
    root.classList.remove("fe-not-allowed", "fe-busy");
    for (const node of blockEls.values()) node.classList.remove("fe-dragging");
  }

  /** Pan when a dragged card or link reaches the border of the canvas. */
  function autoPan(x, y) {
    const r = viewport.getBoundingClientRect();
    if (x < r.left + AUTO_PAN_MARGIN) camera.x += AUTO_PAN_STEP;
    else if (x > r.right - AUTO_PAN_MARGIN) camera.x -= AUTO_PAN_STEP;
    if (y < r.top + AUTO_PAN_MARGIN) camera.y += AUTO_PAN_STEP;
    else if (y > r.bottom - AUTO_PAN_MARGIN) camera.y -= AUTO_PAN_STEP;
    applyCamera();
  }

  function dragBlock(g, x, y) {
    const p = toWorld(x, y);
    positions[g.id] = { x: snap(p.x - g.grab.x), y: snap(p.y - g.grab.y) };
    placeElement(g.id);
    drawEdges();
  }

  listen(root, "pointerdown", (ev) => {
    if (ev.pointerType === "mouse" && ev.button !== 0 && ev.button !== 1) return;
    const t = ev.target;
    if (!(t instanceof Element)) return;
    try {
      root.focus({ preventScroll: true });
    } catch (_err) {
      root.focus();
    }
    if (t.closest(".fe-del, .fe-edge-x, .fe-tools, .fe-menu")) return; // handled by click
    const base = { startX: ev.clientX, startY: ev.clientY, moved: false, pointerId: ev.pointerId };

    const pal = t.closest(".fe-pal-btn");
    if (pal) {
      const item = view.library[Number(pal.dataset.idx)];
      if (!item) return;
      gesture = Object.assign(base, { type: "palette", item });
      ev.preventDefault();
      return;
    }
    if (ev.button !== 1) {
      const handle = t.closest(".fe-handle");
      if (handle) {
        const id = handle.closest(".fe-block").dataset.id;
        const port = portsOf(blockById.get(id))[Number(handle.dataset.index)];
        const origin = Object.assign({ edge: port.edge }, portPoint(id, port));
        gesture = Object.assign(base, { type: "connect", from: { id, side: port.side }, origin });
        ev.preventDefault();
        return;
      }
      const blk = t.closest(".fe-block");
      if (blk) {
        const id = blk.dataset.id;
        const p = toWorld(ev.clientX, ev.clientY);
        gesture = Object.assign(base, {
          type: "block",
          id,
          start: positions[id],
          grab: { x: p.x - positions[id].x, y: p.y - positions[id].y },
        });
        ev.preventDefault();
        return;
      }
      const edge = t.closest(".fe-edge");
      if (edge) {
        selectEdge(edgeKey(edge.dataset.source, edge.dataset.target));
        ev.preventDefault();
        return;
      }
    }
    if (t.closest(".fe-viewport")) {
      gesture = Object.assign(base, { type: "pan", camera: { x: camera.x, y: camera.y } });
      ev.preventDefault();
    }
  });

  listen(window, "pointermove", (ev) => {
    if (!gesture || ev.pointerId !== gesture.pointerId) return;
    const dx = ev.clientX - gesture.startX;
    const dy = ev.clientY - gesture.startY;
    if (!gesture.moved) {
      if (Math.hypot(dx, dy) < DRAG_THRESHOLD) return;
      gesture.moved = true;
      root.classList.add("fe-busy");
      if (gesture.type === "palette") {
        ghost = h("div", "fe-ghost", gesture.item.label);
        root.appendChild(ghost);
      } else if (gesture.type === "block") {
        const el = blockEls.get(gesture.id);
        el.classList.add("fe-dragging");
      }
    }

    if (gesture.type === "palette") {
      ghost.style.left = ev.clientX + 10 + "px";
      ghost.style.top = ev.clientY + 10 + "px";
      viewport.classList.toggle("fe-drop-ok", inViewport(ev.clientX, ev.clientY));
    } else if (gesture.type === "block") {
      autoPan(ev.clientX, ev.clientY);
      dragBlock(gesture, ev.clientX, ev.clientY);
      markTarget(mergeTarget(gesture.id, ev.clientX, ev.clientY), true);
    } else if (gesture.type === "connect") {
      autoPan(ev.clientX, ev.clientY);
      setRubber(gesture.origin, toWorld(ev.clientX, ev.clientY));
      const target = hit(ev.clientX, ev.clientY, gesture.from.id);
      const link = target === null ? null : connection(gesture.from, target);
      markTarget(target === null ? null : target.id, link !== null && link.ok);
    } else if (gesture.type === "pan") {
      camera.x = gesture.camera.x + dx;
      camera.y = gesture.camera.y + dy;
      camera.manual = true;
      applyCamera();
    }
  });

  function finishGesture(ev, cancelled) {
    if (!gesture || ev.pointerId !== gesture.pointerId) return;
    const g = gesture;
    gesture = null;
    resetVisuals();
    const x = ev.clientX;
    const y = ev.clientY;
    if (cancelled) {
      if (g.type === "block") restore(g);
      return;
    }

    if (g.type === "palette") {
      const add = { op: "add", preset: g.item.preset, column: g.item.column, index: columnCount(g.item.column) };
      if (!g.moved) {
        store.pending = null;
        save();
        emit(add);
      } else if (inViewport(x, y)) {
        const p = toWorld(x, y);
        const height = g.item.column === "bus" ? BUS_H : NODE_H;
        store.pending = { x: snap(p.x - NODE_W / 2), y: snap(p.y - height / 2), at: Date.now() };
        save();
        emit(add);
      }
    } else if (g.type === "block") {
      if (!g.moved) {
        selectEdge(null);
        // A click on a cell goes into it; on a port, to the other end of its link.
        if (blockById.get(g.id).nav) emit({ op: "enter", id: g.id });
        else if (g.id !== view.selected) emit({ op: "select", id: g.id });
        return;
      }
      const over = mergeTarget(g.id, x, y);
      if (over !== null) {
        restore(g); // the members come back here if the group is dissolved
        store.pending = { x: positions[over].x, y: positions[over].y, at: Date.now() };
        save();
        emit({ op: "merge", source: g.id, target: over });
      } else {
        store.positions[g.id] = positions[g.id];
        camera.manual = true;
        save();
      }
    } else if (g.type === "connect") {
      const target = hit(x, y, g.from.id);
      const link = target === null ? null : connection(g.from, target);
      if (link !== null) emit({ op: "connect", source: link.source, target: link.target });
    } else if (g.type === "pan") {
      if (g.moved) {
        save();
      } else {
        selectEdge(null);
        if (view.selected !== null) emit({ op: "select", id: null });
      }
    }
  }

  function restore(g) {
    positions[g.id] = g.start;
    placeElement(g.id);
    drawEdges();
  }

  listen(window, "pointerup", (ev) => finishGesture(ev, false));
  listen(window, "pointercancel", (ev) => finishGesture(ev, true));

  listen(
    viewport,
    "wheel",
    (ev) => {
      if (!ev.ctrlKey && !ev.metaKey) return; // a plain wheel keeps scrolling the page
      ev.preventDefault();
      zoomAt(Math.exp(-clamp(ev.deltaY, -60, 60) * 0.004), ev.clientX, ev.clientY);
    },
    { passive: false }
  );

  let arrangeTimer = 0;
  function useTool(name) {
    if (name === "in") zoomAt(1.2);
    else if (name === "out") zoomAt(1 / 1.2);
    else if (name === "fit") {
      camera.manual = false;
      fit();
      save();
    } else if (name === "arrange") {
      if (!arrange.classList.contains("fe-confirm")) {
        // It discards the positions chosen by hand: ask with a second click.
        arrange.classList.add("fe-confirm");
        arrange.textContent = "¿Descartar posiciones?";
        arrangeTimer = window.setTimeout(disarm, 4000);
        return;
      }
      disarm();
      Object.assign(positions, autoLayout(view.blocks, view.edges, view.columns));
      store.positions = Object.assign({}, positions);
      for (const id of blockEls.keys()) placeElement(id);
      drawEdges();
      camera.manual = false;
      fit();
      save();
    }
  }
  function disarm() {
    window.clearTimeout(arrangeTimer);
    arrange.classList.remove("fe-confirm");
    arrange.textContent = "Reorganizar";
  }

  listen(root, "click", (ev) => {
    const t = ev.target;
    if (!(t instanceof Element)) return;
    const tool = t.closest(".fe-tool");
    if (tool) {
      useTool(tool.dataset.tool);
      return;
    }
    const del = t.closest(".fe-del");
    if (del) {
      ev.stopPropagation();
      const blk = del.closest(".fe-block");
      if (blk) emit({ op: "delete_block", id: blk.dataset.id });
      return;
    }
    const x = t.closest(".fe-edge-x");
    if (x) {
      ev.stopPropagation();
      const edge = x.closest(".fe-edge");
      if (edge) {
        ui.selectedEdge = null;
        emit({ op: "delete_edge", source: edge.dataset.source, target: edge.dataset.target });
      }
    }
  });

  let menu = null;
  function closeMenu() {
    if (menu) {
      menu.remove();
      menu = null;
    }
  }
  listen(root, "contextmenu", (ev) => {
    const t = ev.target;
    if (!(t instanceof Element)) return;
    const blk = t.closest(".fe-block");
    closeMenu();
    if (!blk) return;
    const b = blockById.get(blk.dataset.id);
    if (!b || !b.group) return;
    ev.preventDefault();
    menu = h("div", "fe-menu");
    const item = h("button", "fe-menu-item", "Disolver agrupación «" + b.label + "»");
    item.type = "button";
    item.addEventListener("click", (e) => {
      e.stopPropagation();
      closeMenu();
      emit({ op: "split", id: b.id });
    });
    menu.appendChild(item);
    const rect = root.getBoundingClientRect();
    menu.style.left = ev.clientX - rect.left + "px";
    menu.style.top = ev.clientY - rect.top + "px";
    root.appendChild(menu);
  });
  listen(window, "pointerdown", (ev) => {
    // composedPath: the target is retargeted to the host outside the shadow root
    if (menu && !ev.composedPath().includes(menu)) closeMenu();
  });

  listen(root, "keydown", (ev) => {
    if (ev.key === "Escape") {
      if (gesture) {
        if (gesture.type === "block") restore(gesture);
        gesture = null;
        resetVisuals();
      } else if (menu || ui.selectedEdge) {
        closeMenu();
        selectEdge(null);
      } else if (inside) {
        ev.preventDefault();
        emit({ op: "back" }); // from a cell back to the top level
      }
      return;
    }
    // Only Supr deletes (Backspace is too easy to press by mistake); the app asks to confirm.
    if (ev.key !== "Delete") return;
    const t = ev.target;
    if (t instanceof Element && t.closest("input, textarea, [contenteditable='true']")) return;
    if (ui.selectedEdge) {
      const edge = view.edges.find((e) => edgeKey(e.source, e.target) === ui.selectedEdge);
      ui.selectedEdge = null;
      if (edge && !isFixed(edge)) {
        ev.preventDefault();
        emit({ op: "delete_edge", source: edge.source, target: edge.target });
      }
    } else if (view.selected !== null && !(blockById.get(view.selected) || {}).locked) {
      ev.preventDefault();
      emit({ op: "delete_block", id: view.selected });
    }
  });

  // ---------------------------------------------------------------------- cleanup
  let disposed = false;
  const cleanup = () => {
    if (disposed) return;
    disposed = true;
    gesture = null;
    removeGhost();
    closeMenu();
    window.clearTimeout(arrangeTimer);
    if (resizeObserver) resizeObserver.disconnect();
    for (const dispose of disposers.splice(0)) dispose();
  };
  host[STATE_KEY] = { ui, cleanup };
  return cleanup;
}

function edgeKey(source, target) {
  return source + "\u0000" + target;
}

function contains(rect, x, y) {
  return x >= rect.left && x <= rect.right && y >= rect.top && y <= rect.bottom;
}
