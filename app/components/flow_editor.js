// milp_energy flow editor: a dependency-free Streamlit (components.v2) widget.
//
// Python owns the model: it sends a `view` (columns, blocks, edges, library,
// selection) and receives one `action` trigger per user gesture. This module
// keeps no model state; it only remembers purely visual UI state (scroll
// position, selected edge) between re-renders of the same mount.

const SVG_NS = "http://www.w3.org/2000/svg";
const STATE_KEY = "__milpEnergyFlowEditor";
const DRAG_THRESHOLD = 4;
const ARROW_LEN = 7;
const ARROW_HALF_WIDTH = 3.5;
const DARK_TEXT_BUS_COLORS = new Set(["#eda100", "#c98500"]);
const DEFAULT_BUS_COLOR = "#898781";
const EDGE_COLOR = "#898781";
const AUTO_SCROLL_MARGIN = 28;
const AUTO_SCROLL_STEP = 10;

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

function normaliseView(data) {
  const raw = data && typeof data === "object" ? data : {};
  const columns = asArray(raw.columns)
    .filter((c) => c && typeof c.id === "string")
    .map((c) => ({ id: c.id, label: c.label != null ? String(c.label) : c.id }));
  const columnIds = new Set(columns.map((c) => c.id));
  const seen = new Set();
  const blocks = [];
  for (const b of asArray(raw.blocks)) {
    if (!b || typeof b.id !== "string" || seen.has(b.id) || !columnIds.has(b.column)) continue;
    seen.add(b.id);
    blocks.push({
      id: b.id,
      column: b.column,
      label: b.label != null ? String(b.label) : b.id,
      subtitle: b.subtitle != null ? String(b.subtitle) : "",
      color: typeof b.color === "string" && b.color ? b.color : null,
      ok: b.ok !== false,
      problems: asArray(b.problems).map(String),
      kind: b.kind != null ? String(b.kind) : "",
      carrier: b.carrier != null ? String(b.carrier) : "",
      group: b.group === true,
      members: asArray(b.members).map(String),
      locked: b.locked === true,
    });
  }
  const edges = asArray(raw.edges)
    .filter((e) => e && seen.has(e.source) && seen.has(e.target))
    .map((e) => ({
      source: e.source,
      target: e.target,
      bidirectional: e.bidirectional === true,
      color: typeof e.color === "string" && e.color ? e.color : EDGE_COLOR,
    }));
  const library = asArray(raw.library)
    .filter((p) => p && typeof p.preset === "string" && columnIds.has(p.column))
    .map((p) => ({
      preset: p.preset,
      label: p.label != null ? String(p.label) : p.preset,
      group: p.group != null ? String(p.group) : "",
      column: p.column,
    }));
  const selected = typeof raw.selected === "string" && seen.has(raw.selected) ? raw.selected : null;
  const height = Number.isFinite(raw.height) && raw.height > 120 ? raw.height : 560;
  return { columns, blocks, edges, library, selected, dark: raw.dark === true, height };
}

function edgeKey(source, target) {
  return source + "\u0000" + target;
}

function contains(rect, x, y) {
  return x >= rect.left && x <= rect.right && y >= rect.top && y <= rect.bottom;
}

export default function (component) {
  const { data, setTriggerValue, parentElement } = component;
  const host = parentElement;

  // Re-invocations on the same mount: dispose of the previous render first.
  const previous = host[STATE_KEY];
  const ui = previous ? previous.ui : { scrollTop: 0, selectedEdge: null };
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

  const columnIndex = new Map(view.columns.map((c, i) => [c.id, i]));
  const columnLabel = new Map(view.columns.map((c) => [c.id, c.label]));
  const blockById = new Map(view.blocks.map((b) => [b.id, b]));
  const blocksByColumn = new Map(view.columns.map((c) => [c.id, []]));
  for (const b of view.blocks) blocksByColumn.get(b.column).push(b);
  if (ui.selectedEdge && !view.edges.some((e) => edgeKey(e.source, e.target) === ui.selectedEdge)) {
    ui.selectedEdge = null;
  }

  // ---------------------------------------------------------------- DOM build
  const root = h("div", "fe-root" + (view.dark ? " fe-dark" : ""));
  root.tabIndex = 0;
  root.style.height = view.height + "px";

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
    const btn = h("button", "fe-pal-btn", item.label);
    btn.type = "button";
    btn.dataset.idx = String(idx);
    btn.title =
      "Añadir «" + item.label + "»: clic o arrastrar a la columna «" +
      (columnLabel.get(item.column) || item.column) + "»";
    group.appendChild(btn);
  });
  if (view.library.length > 0) root.appendChild(palette);

  const canvas = h("div", "fe-canvas");
  const stage = h("div", "fe-stage");
  const svg = s("svg", { class: "fe-edges" });
  const edgeLayer = s("g", { class: "fe-edge-layer" });
  const rubberLayer = s("g", { class: "fe-rubber-layer" });
  svg.appendChild(edgeLayer);
  svg.appendChild(rubberLayer);
  stage.appendChild(svg);

  const columnsWrap = h("div", "fe-columns");
  const columnEls = new Map();
  const blockEls = new Map();
  for (const col of view.columns) {
    const colEl = h("div", "fe-col");
    colEl.dataset.col = col.id;
    colEl.appendChild(h("div", "fe-col-head", col.label));
    const body = h("div", "fe-col-body");
    const colBlocks = blocksByColumn.get(col.id);
    if (colBlocks.length === 0) body.appendChild(h("div", "fe-empty", "Arrastra aquí"));
    for (const b of colBlocks) {
      const isBus = col.id === "bus";
      const blk = h("div", "fe-block " + (isBus ? "fe-bus" : "fe-box"));
      blk.dataset.id = b.id;
      if (b.kind) blk.dataset.kind = b.kind;
      if (!b.ok) blk.classList.add("fe-bad");
      if (b.id === view.selected) blk.classList.add("fe-selected");
      if (isBus) {
        const fill = b.color || DEFAULT_BUS_COLOR;
        blk.style.background = fill;
        blk.style.borderColor = fill;
        blk.style.color = DARK_TEXT_BUS_COLORS.has(fill.toLowerCase()) ? "#0b0b0b" : "#ffffff";
        blk.appendChild(h("div", "fe-label", b.label));
        blk.title = b.subtitle ? b.label + " · " + b.subtitle : b.label;
        if (b.group) {
          blk.classList.add("fe-group-bus");
          blk.title +=
            "\nAgrupa: " + b.members.join(", ") + "\nClic derecho: disolver la agrupación";
        } else {
          blk.title += "\nArrastra sobre otro bus del mismo vector para fusionarlos";
        }
      } else {
        if (b.color) blk.style.setProperty("--fe-accent", b.color);
        blk.appendChild(h("div", "fe-label", b.label));
        if (b.subtitle) blk.appendChild(h("div", "fe-sub", b.subtitle));
        blk.title = b.subtitle ? b.label + "\n" + b.subtitle : b.label;
      }
      if (!b.ok) {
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
      const handleR = h("span", "fe-handle fe-handle-r");
      handleR.title = "Arrastra para conectar";
      blk.appendChild(handleR);
      if (isBus) {
        const handleL = h("span", "fe-handle fe-handle-l");
        handleL.title = "Arrastra para conectar";
        blk.appendChild(handleL);
      }
      body.appendChild(blk);
      blockEls.set(b.id, blk);
    }
    colEl.appendChild(body);
    columnsWrap.appendChild(colEl);
    columnEls.set(col.id, colEl);
  }
  stage.appendChild(columnsWrap);
  const insertLine = h("div", "fe-insert");
  stage.appendChild(insertLine);
  canvas.appendChild(stage);
  root.appendChild(canvas);
  host.appendChild(root);
  if (hadFocus) {
    try {
      root.focus({ preventScroll: true });
    } catch (_err) {
      root.focus();
    }
  }

  canvas.scrollTop = ui.scrollTop || 0;
  listen(canvas, "scroll", () => {
    ui.scrollTop = canvas.scrollTop;
  });

  // -------------------------------------------------------------- geometry
  const toStage = (rect, sRect) => ({
    left: rect.left - sRect.left,
    right: rect.right - sRect.left,
    top: rect.top - sRect.top,
    bottom: rect.bottom - sRect.top,
    cy: (rect.top + rect.bottom) / 2 - sRect.top,
  });

  function drawEdges() {
    if (!root.isConnected) return;
    const sRect = stage.getBoundingClientRect();
    svg.setAttribute("width", String(Math.max(stage.scrollWidth, 1)));
    svg.setAttribute("height", String(Math.max(stage.scrollHeight, 1)));
    while (edgeLayer.firstChild) edgeLayer.removeChild(edgeLayer.firstChild);

    const rects = new Map();
    for (const [id, node] of blockEls) rects.set(id, toStage(node.getBoundingClientRect(), sRect));

    // Decide which side of each block an edge attaches to, then spread ports.
    const geo = [];
    const ports = new Map();
    const addPort = (id, side, entry) => {
      const key = id + "|" + side;
      if (!ports.has(key)) ports.set(key, []);
      ports.get(key).push(entry);
    };
    view.edges.forEach((e) => {
      const a = rects.get(e.source);
      const b = rects.get(e.target);
      if (!a || !b) return;
      const ci = columnIndex.get(blockById.get(e.source).column);
      const cj = columnIndex.get(blockById.get(e.target).column);
      let sSide = "r";
      let tSide = "l";
      if (ci > cj) {
        sSide = "l";
        tSide = "r";
      } else if (ci === cj) {
        tSide = "r";
      }
      const g = { edge: e, a, b, sSide, tSide, y0: a.cy, y1: b.cy };
      geo.push(g);
      addPort(e.source, sSide, { g, end: "s", other: b.cy });
      addPort(e.target, tSide, { g, end: "t", other: a.cy });
    });
    for (const [key, list] of ports) {
      const rect = rects.get(key.slice(0, key.lastIndexOf("|")));
      list.sort((p, q) => p.other - q.other);
      const n = list.length;
      const height = rect.bottom - rect.top;
      const spread = n > 1 ? Math.min(height * 0.6, (n - 1) * 8) : 0;
      list.forEach((p, k) => {
        const y = rect.cy - spread / 2 + (n > 1 ? (spread * k) / (n - 1) : 0);
        if (p.end === "s") p.g.y0 = y;
        else p.g.y1 = y;
      });
    }

    for (const g of geo) {
      const e = g.edge;
      const key = edgeKey(e.source, e.target);
      const d0 = g.sSide === "r" ? 1 : -1;
      const d1 = g.tSide === "r" ? 1 : -1;
      const x0 = g.sSide === "r" ? g.a.right : g.a.left;
      const x1 = g.tSide === "r" ? g.b.right : g.b.left;
      const sx = e.bidirectional ? x0 + d0 * ARROW_LEN : x0;
      const ex = x1 + d1 * ARROW_LEN;
      const c = Math.max(30, Math.abs(ex - sx) * 0.45);
      const p1x = sx + d0 * c;
      const p2x = ex + d1 * c;
      const d = `M ${sx} ${g.y0} C ${p1x} ${g.y0}, ${p2x} ${g.y1}, ${ex} ${g.y1}`;

      const group = s("g", { class: "fe-edge" + (ui.selectedEdge === key ? " fe-edge-sel" : "") });
      group.dataset.source = e.source;
      group.dataset.target = e.target;
      group.appendChild(s("path", { class: "fe-edge-line", d, stroke: e.color }));
      const arrow = (tipX, tipY, dir) =>
        s("polygon", {
          class: "fe-edge-arrow",
          points: `${tipX},${tipY} ${tipX + dir * ARROW_LEN},${tipY - ARROW_HALF_WIDTH} ${tipX + dir * ARROW_LEN},${tipY + ARROW_HALF_WIDTH}`,
          fill: e.color,
        });
      group.appendChild(arrow(x1, g.y1, d1));
      if (e.bidirectional) group.appendChild(arrow(x0, g.y0, d0));
      group.appendChild(s("path", { class: "fe-edge-hit", d }));

      // Midpoint of the cubic bezier (t = 0.5) for the delete button.
      const mx = (sx + 3 * p1x + 3 * p2x + ex) / 8;
      const my = (g.y0 + 3 * g.y0 + 3 * g.y1 + g.y1) / 8;
      const x = s("g", { class: "fe-edge-x", transform: `translate(${mx} ${my})` });
      const title = s("title");
      title.textContent = "Eliminar conexión " + e.source + " → " + e.target;
      x.appendChild(title);
      x.appendChild(s("circle", { r: 7 }));
      x.appendChild(s("path", { d: "M -3 -3 L 3 3 M 3 -3 L -3 3" }));
      group.appendChild(x);
      edgeLayer.appendChild(group);
    }
  }

  drawEdges();
  let resizeObserver = null;
  if (typeof ResizeObserver !== "undefined") {
    resizeObserver = new ResizeObserver(() => drawEdges());
    resizeObserver.observe(stage);
    resizeObserver.observe(canvas);
  }
  const rafId = requestAnimationFrame(drawEdges);

  // ------------------------------------------------------------ hit testing
  function columnAt(x) {
    for (const [id, node] of columnEls) {
      const r = node.getBoundingClientRect();
      if (x >= r.left - 20 && x <= r.right + 20) return id;
    }
    return null;
  }

  function blockAt(x, y) {
    for (const [id, node] of blockEls) {
      if (contains(node.getBoundingClientRect(), x, y)) return id;
    }
    return null;
  }

  function indexAt(colId, y, excludeId) {
    let index = 0;
    for (const b of blocksByColumn.get(colId) || []) {
      if (b.id === excludeId) continue;
      const r = blockEls.get(b.id).getBoundingClientRect();
      if ((r.top + r.bottom) / 2 < y) index += 1;
    }
    return index;
  }

  function showInsert(colId, index, excludeId) {
    const sRect = stage.getBoundingClientRect();
    const colEl = columnEls.get(colId);
    const body = colEl.querySelector(".fe-col-body");
    const cRect = body.getBoundingClientRect();
    const others = (blocksByColumn.get(colId) || []).filter((b) => b.id !== excludeId);
    let y;
    if (others.length === 0) {
      y = cRect.top + 6;
    } else if (index < others.length) {
      y = blockEls.get(others[index].id).getBoundingClientRect().top - 5;
    } else {
      y = blockEls.get(others[others.length - 1].id).getBoundingClientRect().bottom + 5;
    }
    insertLine.style.display = "block";
    insertLine.style.left = cRect.left - sRect.left + 6 + "px";
    insertLine.style.width = Math.max(cRect.width - 12, 10) + "px";
    insertLine.style.top = y - sRect.top - 1 + "px";
  }

  function hideInsert() {
    insertLine.style.display = "none";
  }

  function markColumns(goodId, badId) {
    for (const [id, node] of columnEls) {
      node.classList.toggle("fe-drop-ok", id === goodId);
      node.classList.toggle("fe-drop-bad", id === badId);
    }
    root.classList.toggle("fe-not-allowed", badId !== null);
  }

  function markTarget(id, ok) {
    for (const [bid, node] of blockEls) {
      node.classList.toggle("fe-target-ok", bid === id && ok);
      node.classList.toggle("fe-target-bad", bid === id && !ok);
    }
    root.classList.toggle("fe-not-allowed", id !== null && !ok);
  }

  function autoScroll(y) {
    const r = canvas.getBoundingClientRect();
    if (y < r.top + AUTO_SCROLL_MARGIN) canvas.scrollTop -= AUTO_SCROLL_STEP;
    else if (y > r.bottom - AUTO_SCROLL_MARGIN) canvas.scrollTop += AUTO_SCROLL_STEP;
  }

  function handleCenter(handleEl) {
    const sRect = stage.getBoundingClientRect();
    const r = handleEl.getBoundingClientRect();
    return { x: (r.left + r.right) / 2 - sRect.left, y: (r.top + r.bottom) / 2 - sRect.top };
  }

  function setRubber(from, x, y) {
    while (rubberLayer.firstChild) rubberLayer.removeChild(rubberLayer.firstChild);
    const sRect = stage.getBoundingClientRect();
    const tx = x - sRect.left;
    const ty = y - sRect.top;
    const c = Math.max(20, Math.abs(tx - from.x) * 0.4);
    const dir = tx >= from.x ? 1 : -1;
    const d = `M ${from.x} ${from.y} C ${from.x + dir * c} ${from.y}, ${tx - dir * c} ${ty}, ${tx} ${ty}`;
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

  // --------------------------------------------------------------- gestures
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
    hideInsert();
    clearRubber();
    markColumns(null, null);
    markTarget(null, true);
    root.classList.remove("fe-not-allowed", "fe-busy");
    for (const node of blockEls.values()) {
      node.classList.remove("fe-dragging");
      node.style.transform = "";
    }
  }

  listen(root, "pointerdown", (ev) => {
    if (ev.pointerType === "mouse" && ev.button !== 0) return;
    const t = ev.target;
    if (!(t instanceof Element)) return;
    try {
      root.focus({ preventScroll: true });
    } catch (_err) {
      root.focus();
    }
    if (t.closest(".fe-del") || t.closest(".fe-edge-x")) return; // handled by click
    const base = {
      startX: ev.clientX,
      startY: ev.clientY,
      startScroll: canvas.scrollTop,
      moved: false,
      pointerId: ev.pointerId,
    };

    const pal = t.closest(".fe-pal-btn");
    if (pal) {
      const item = view.library[Number(pal.dataset.idx)];
      if (!item) return;
      gesture = Object.assign(base, { type: "palette", item });
      ev.preventDefault();
      return;
    }
    const handle = t.closest(".fe-handle");
    if (handle) {
      const blk = handle.closest(".fe-block");
      gesture = Object.assign(base, { type: "connect", from: blk.dataset.id, origin: handleCenter(handle) });
      ev.preventDefault();
      return;
    }
    const blk = t.closest(".fe-block");
    if (blk) {
      const b = blockById.get(blk.dataset.id);
      const list = blocksByColumn.get(b.column);
      gesture = Object.assign(base, { type: "block", id: b.id, column: b.column, index: list.indexOf(b) });
      ev.preventDefault();
      return;
    }
    const edge = t.closest(".fe-edge");
    if (edge) {
      selectEdge(edgeKey(edge.dataset.source, edge.dataset.target));
      ev.preventDefault();
      return;
    }
    if (t.closest(".fe-canvas")) gesture = Object.assign(base, { type: "background" });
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
        blockEls.get(gesture.id).classList.add("fe-dragging");
      }
    }
    if (gesture.type !== "background") autoScroll(ev.clientY);

    if (gesture.type === "palette") {
      ghost.style.left = ev.clientX + 10 + "px";
      ghost.style.top = ev.clientY + 10 + "px";
      const col = columnAt(ev.clientX);
      if (col === null) {
        markColumns(null, null);
        hideInsert();
      } else if (col === gesture.item.column) {
        markColumns(col, null);
        showInsert(col, indexAt(col, ev.clientY, null), null);
      } else {
        markColumns(null, col);
        hideInsert();
      }
    } else if (gesture.type === "block") {
      const offset = dy + (canvas.scrollTop - gesture.startScroll);
      blockEls.get(gesture.id).style.transform = `translateY(${offset}px)`;
      const col = columnAt(ev.clientX);
      const over = mergeTarget(gesture, ev.clientX, ev.clientY);
      if (over !== null) {
        markColumns(null, null);
        hideInsert();
        markTarget(over.id, over.ok);
      } else if (col === gesture.column) {
        markTarget(null, true);
        markColumns(col, null);
        showInsert(col, indexAt(col, ev.clientY, gesture.id), gesture.id);
      } else {
        markColumns(null, col === null ? gesture.column : col);
        hideInsert();
      }
    } else if (gesture.type === "connect") {
      setRubber(gesture.origin, ev.clientX, ev.clientY);
      const target = blockAt(ev.clientX, ev.clientY);
      if (target === null || target === gesture.from) {
        markTarget(null, true);
      } else {
        const ok = blockById.get(target).column !== blockById.get(gesture.from).column;
        markTarget(target, ok);
      }
    }
  });

  // A bus dropped on the middle of another bus merges them (same vector only).
  function mergeTarget(g, x, y) {
    if (g.column !== "bus") return null;
    for (const [id, node] of blockEls) {
      if (id === g.id) continue;
      const b = blockById.get(id);
      if (!b || b.column !== "bus") continue;
      const r = node.getBoundingClientRect();
      const inner = r.height * 0.25;
      if (x >= r.left && x <= r.right && y >= r.top + inner && y <= r.bottom - inner) {
        return { id, ok: b.carrier === blockById.get(g.id).carrier };
      }
    }
    return null;
  }

  function finishGesture(ev, cancelled) {
    if (!gesture || ev.pointerId !== gesture.pointerId) return;
    const g = gesture;
    gesture = null;
    resetVisuals();
    if (cancelled) return;
    const x = ev.clientX;
    const y = ev.clientY;

    if (g.type === "palette") {
      const column = g.item.column;
      if (!g.moved) {
        emit({ op: "add", preset: g.item.preset, column, index: (blocksByColumn.get(column) || []).length });
      } else if (columnAt(x) === column) {
        emit({ op: "add", preset: g.item.preset, column, index: indexAt(column, y, null) });
      }
    } else if (g.type === "block") {
      if (!g.moved) {
        selectEdge(null);
        if (g.id !== view.selected) emit({ op: "select", id: g.id });
      } else {
        const over = mergeTarget(g, x, y);
        if (over !== null) {
          if (over.ok) emit({ op: "merge", source: g.id, target: over.id });
        } else if (columnAt(x) === g.column) {
          const index = indexAt(g.column, y, g.id);
          if (index !== g.index) emit({ op: "move", id: g.id, index });
        }
      }
    } else if (g.type === "connect") {
      const target = blockAt(x, y);
      if (
        target !== null &&
        target !== g.from &&
        blockById.get(target).column !== blockById.get(g.from).column
      ) {
        emit({ op: "connect", source: g.from, target });
      }
    } else if (g.type === "background") {
      if (!g.moved) {
        selectEdge(null);
        if (view.selected !== null) emit({ op: "select", id: null });
      }
    }
  }

  listen(window, "pointerup", (ev) => finishGesture(ev, false));
  listen(window, "pointercancel", (ev) => finishGesture(ev, true));

  listen(root, "click", (ev) => {
    const t = ev.target;
    if (!(t instanceof Element)) return;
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
        gesture = null;
        resetVisuals();
      } else {
        selectEdge(null);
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
      if (edge) {
        ev.preventDefault();
        emit({ op: "delete_edge", source: edge.source, target: edge.target });
      }
    } else if (view.selected !== null && !(blockById.get(view.selected) || {}).locked) {
      ev.preventDefault();
      emit({ op: "delete_block", id: view.selected });
    }
  });

  // ---------------------------------------------------------------- cleanup
  let disposed = false;
  const cleanup = () => {
    if (disposed) return;
    disposed = true;
    gesture = null;
    removeGhost();
    closeMenu();
    cancelAnimationFrame(rafId);
    if (resizeObserver) resizeObserver.disconnect();
    for (const dispose of disposers.splice(0)) dispose();
  };
  host[STATE_KEY] = { ui, cleanup };
  return cleanup;
}
