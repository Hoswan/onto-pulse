import { useEffect, useMemo, useRef, useState, type CSSProperties, type PointerEvent } from "react";
import { Focus, Maximize, Minimize, Minus, Plus, Scan, X } from "lucide-react";
import { useI18n } from "../i18n";
import { businessName, withinView, type Cluster, type MapLink, type MapObject } from "../utils/businessViews";
import { ontologyLayout } from "../utils/ontologyLayout";

const colors = [
  "#3467d6",
  "#13816f",
  "#8050c5",
  "#b45d21",
  "#14769d",
  "#bb4a67",
  "#537c29",
  "#5857bd",
  "#0b8486",
  "#a04e99",
  "#84621a",
];
const color = (i: number) => ({ "--tone": colors[i % colors.length] }) as CSSProperties;
const initial = { x: 0, y: 0, k: 1 };
type Camera = typeof initial;
type Props = {
  groups: Cluster[];
  objects: MapObject[];
  edges: MapLink[];
  scope?: string;
  focus?: string | null;
  edgeFocus?: string | null;
  highlight?: { nodes: string[]; edges: string[]; groups?: string[] };
  open: (scope: string) => void;
  inspect: (id: string) => void;
  inspectEdge: (id: string) => void;
};

export function OntologyCanvas({
  groups,
  objects,
  edges,
  scope,
  focus,
  edgeFocus,
  highlight,
  open,
  inspect,
  inspectEdge,
}: Props) {
  const { tr, lang } = useI18n();
  const canvas = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({ width: 1120, height: 630 });
  const [aspect, setAspect] = useState(1.85);
  // Keep the user's overview intact while exploring an object or path.
  const focusedObject = !highlight ? objects.find((o) => o.id === focus) : undefined;
  const node = focusedObject?.id;
  const [overviewCamera, setOverviewCamera] = useState(initial);
  const [resultCamera, setResultCamera] = useState(initial);
  const resultKey = highlight ? JSON.stringify(highlight) : node || edgeFocus;
  const camera = resultKey ? resultCamera : overviewCamera;
  const setCamera = resultKey ? setResultCamera : setOverviewCamera;
  const [expanded, setExpanded] = useState(false);
  const [hoveredEdge, setHoveredEdge] = useState<string | null>(null);
  const suppressClick = useRef(false);
  const touches = useRef(new Map<number, { x: number; y: number }>());
  const drag = useRef<{ id: number; x: number; y: number; camera: Camera; moved: boolean } | null>(null);
  useEffect(() => {
    const observer = new ResizeObserver(([entry]) => {
      const { width, height } = entry.contentRect;
      if (width && height) {
        setSize({ width, height });
        const fullWidth = canvas.current?.closest(".living-main-split")?.clientWidth || width;
        setAspect(fullWidth < 550 ? 0.7 : fullWidth < 800 ? 1.25 : 1.85);
      }
    });
    observer.observe(canvas.current!);
    return () => observer.disconnect();
  }, []);
  useEffect(() => {
    if (!expanded) return;
    const close = (e: KeyboardEvent) => {
      if (e.key === "Escape") setExpanded(false);
    };
    document.addEventListener("keydown", close);
    return () => document.removeEventListener("keydown", close);
  }, [expanded]);
  // Preserve the arrangement while opening the inspector or tracing a path.
  const layout = useMemo(
    () => ontologyLayout(groups, objects, edges, aspect),
    [groups, objects, edges, aspect],
  );
  const { regions, wires } = layout;
  const fit = Math.min(size.width / layout.width, size.height / layout.height, 1.35);
  const scale = fit * camera.k;
  const originX = (size.width - layout.width * scale) / 2 + camera.x;
  const originY = (size.height - layout.height * scale) / 2 + camera.y;
  const active = groups.find((g) => g.key === scope);
  // Keep the full topology for placement and traversal. Only an explicit
  // selection produces interactive edges, never pointer or keyboard focus.
  const requested = new Set(highlight?.edges);
  const shown = wires.filter(({ edge }) => {
    if (highlight) return requested.has(edge.id);
    if (node) return edge.source === node || edge.target === node;
    return edge.id === edgeFocus;
  });
  const wire = shown.find(({ edge }) => edge.id === (hoveredEdge || (!highlight && edgeFocus)));
  const highlighted = !!(node || shown.length || highlight || active);
  const lit = new Set(highlight?.nodes);
  if (node) lit.add(node);
  if (active && !node && !shown.length && !highlight) for (const id of active.ids) lit.add(id);
  for (const { edge } of shown) {
    lit.add(edge.source);
    lit.add(edge.target);
  }
  const crossCount = (focusedObject ? shown : wires).filter((w) => !w.internal).length;
  const linkName = (e: MapLink) =>
    (lang === "en" ? e.display_name_en : e.display_name) || e.display_name || e.label;
  const label = (w: (typeof wires)[number]) =>
    [businessName(w.from.object), linkName(w.edge), businessName(w.to.object)].join(" → ");
  const selectedRegion = regions.find((r) => r.group === active);
  const reset = () => {
    setOverviewCamera(initial);
    setResultCamera(initial);
    setHoveredEdge(null);
    if (scope || focus || edgeFocus || highlight) open("");
  };
  const zoom = (factor: number, x = 0, y = 0) => {
    setCamera((prev) => {
      const k = Math.min(Math.max(5, 2 / fit), Math.max(1, prev.k * factor));
      return k === 1
        ? initial
        : { k, x: x + ((prev.x - x) * k) / prev.k, y: y + ((prev.y - y) * k) / prev.k };
    });
  };
  const zoomRegion = () => {
    if (!selectedRegion) return;
    const { x, y, width, height } = selectedRegion;
    const s = Math.max(fit, Math.min(size.width / (width + 50), size.height / (height + 50), 2.2));
    setCamera({
      k: s / fit,
      x: (layout.width / 2 - x - width / 2) * s,
      y: (layout.height / 2 - y - height / 2) * s,
    });
  };
  useEffect(() => {
    const el = canvas.current!;
    const wheel = (event: WheelEvent) => {
      if (!event.ctrlKey && !event.metaKey) return;
      event.preventDefault();
      const rect = el.getBoundingClientRect();
      zoom(
        Math.exp(-event.deltaY * 0.006),
        event.clientX - rect.left - rect.width / 2,
        event.clientY - rect.top - rect.height / 2,
      );
    };
    el.addEventListener("wheel", wheel, { passive: false });
    return () => el.removeEventListener("wheel", wheel);
  }, [fit, setCamera]);
  useEffect(() => {
    setOverviewCamera(initial);
  }, [scope, aspect, expanded]);
  useEffect(() => {
    setHoveredEdge(null);
    setResultCamera(initial);
  }, [resultKey, aspect, expanded]);
  function pan(event: PointerEvent<HTMLDivElement>) {
    const points = touches.current;
    if (points.has(event.pointerId)) {
      const other = [...points].find(([id]) => id !== event.pointerId)?.[1];
      const prev = points.get(event.pointerId)!;
      const next = { x: event.clientX, y: event.clientY };
      points.set(event.pointerId, next);
      if (other) {
        const before = Math.hypot(other.x - prev.x, other.y - prev.y);
        const after = Math.hypot(other.x - next.x, other.y - next.y);
        const rect = event.currentTarget.getBoundingClientRect();
        if (before > 0 && after > 0)
          zoom(
            after / before,
            (other.x + next.x - rect.width) / 2 - rect.left,
            (other.y + next.y - rect.height) / 2 - rect.top,
          );
        return;
      }
    }
    const start = drag.current;
    if (!start || start.id !== event.pointerId) return;
    if (!event.buttons) {
      endPan(event);
      return;
    }
    const x = event.clientX - start.x,
      y = event.clientY - start.y;
    if (!start.moved && Math.hypot(x, y) < 5) return;
    if (!start.moved) {
      event.currentTarget.setPointerCapture(event.pointerId);
      suppressClick.current = true;
      start.moved = true;
      setHoveredEdge(null);
    }
    setCamera({ ...start.camera, x: start.camera.x + x, y: start.camera.y + y });
  }
  function endPan(event: PointerEvent<HTMLDivElement>) {
    touches.current.delete(event.pointerId);
    drag.current = null;
  }
  const internal = active ? wires.filter((w) => withinView(w.edge, active)).length : 0;
  const external = active
    ? wires.filter((w) => active.ids.has(w.edge.source) !== active.ids.has(w.edge.target)).length
    : 0;
  const shared = regions.some((r) => r.members.some((m) => m.shared));
  const fitLabel = tr("显示全图", "Fit all");
  const expandLabel = expanded ? tr("退出全屏", "Exit full screen") : tr("全屏查看", "Full screen");
  return (
    <>
      <div
        className="arch-canvas"
        ref={canvas}
        data-expanded={expanded}
        data-zoomed={camera.k > 1}
        aria-label={tr("本体关系画布", "Ontology canvas")}
        role="group"
        tabIndex={0}
        onKeyDown={(e) => {
          if (e.key === "+" || e.key === "=") zoom(1.3);
          else if (e.key === "-") zoom(1 / 1.3);
          else if (e.key === "0") reset();
          else if (e.target === e.currentTarget && e.key.startsWith("Arrow")) {
            e.preventDefault();
            setCamera((c) => ({
              ...c,
              x: c.x + (e.key === "ArrowLeft" ? 50 : e.key === "ArrowRight" ? -50 : 0),
              y: c.y + (e.key === "ArrowUp" ? 50 : e.key === "ArrowDown" ? -50 : 0),
            }));
          }
        }}
        onPointerDown={(e) => {
          suppressClick.current = false;
          if (e.pointerType === "touch") {
            touches.current.set(e.pointerId, { x: e.clientX, y: e.clientY });
            if (touches.current.size > 1) {
              drag.current = null;
              suppressClick.current = true;
              setHoveredEdge(null);
              return;
            }
          }
          if (e.button === 0 && e.isPrimary)
            drag.current = { id: e.pointerId, x: e.clientX, y: e.clientY, camera, moved: false };
        }}
        onPointerMove={pan}
        onPointerUp={endPan}
        onPointerCancel={endPan}
        onClickCapture={(e) => {
          if (suppressClick.current && e.detail) {
            e.stopPropagation();
            suppressClick.current = false;
          }
        }}
        onClick={(e) => {
          if (!(e.target as Element).closest("button,[role=button]")) reset();
        }}
        onPointerLeave={(e) => {
          setHoveredEdge(null);
          if (!e.currentTarget.hasPointerCapture(e.pointerId)) endPan(e);
        }}
      >
        <div
          className="arch-scene"
          style={{
            width: layout.width,
            height: layout.height,
            transform: `translate(${originX}px,${originY}px) scale(${scale})`,
          }}
        >
          {regions.map(({ group, x, y, width, height }, i) => (
            <div
              aria-hidden
              key={group.key}
              className="arch-boundary"
              style={{ ...color(i), left: x, top: y, width, height }}
              data-active={group === active || highlight?.groups?.includes(group.key)}
            />
          ))}
          <svg className="arch-links" width={layout.width} height={layout.height}>
            {shown.map((w) => {
              const { edge, internal, d } = w;
              const lit = !wire || wire.edge.id === edge.id;
              const text = label(w);
              return (
                <g
                  className="arch-wire"
                  key={edge.id}
                  role="button"
                  tabIndex={0}
                  aria-label={text}
                  data-type={internal ? "internal" : "cross"}
                  data-lit={lit}
                  onClick={() => inspectEdge(edge.id)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" || e.key === " ") {
                      e.preventDefault();
                      inspectEdge(edge.id);
                    }
                  }}
                  onPointerMove={(e) => {
                    if (e.pointerType === "mouse" && !e.buttons && hoveredEdge !== edge.id)
                      setHoveredEdge(edge.id);
                  }}
                  onPointerLeave={() => setHoveredEdge(null)}
                  onFocus={(e) => {
                    if (e.target.matches(":focus-visible")) setHoveredEdge(edge.id);
                  }}
                  onBlur={() => setHoveredEdge(null)}
                >
                  <title>{text}</title>
                  <path d={d} className="arch-hit" />
                  <path d={d} className="arch-line" />
                  <path className="arch-arrow" transform={w.arrow} d="M-4 -4 L4 0 L-4 4 Z" />
                </g>
              );
            })}
          </svg>
          {regions.map(({ group, x, y, width, members }, i) => {
            const drift = members.filter((m) => m.object.drift_status !== "healthy").length;
            return (
              <div className="arch-module" key={group.key} style={color(i)}>
                <button
                  className="arch-title"
                  style={{ left: x + width / 2, top: y + 15, maxWidth: width - 8 }}
                  title={group.description || group.title}
                  aria-label={group.title}
                  aria-pressed={active === group}
                  onClick={() => open(active === group ? "" : group.key)}
                >
                  <strong>{group.title}</strong>
                  <span>{members.length}</span>
                  {!!drift && <em>{tr(`${drift} 待核验`, `${drift} to check`)}</em>}
                </button>
                {members.map((m) => {
                  const o = m.object;
                  const name = businessName(o);
                  return (
                    <button
                      key={o.id}
                      className="arch-node"
                      style={{ left: m.x, top: m.y, width: m.width }}
                      data-shared={m.shared}
                      data-lit={highlighted ? lit.has(o.id) : undefined}
                      aria-pressed={node === o.id}
                      title={
                        name +
                        (m.shared
                          ? " · " +
                            groups
                              .filter((g) => g.ids.has(o.id))
                              .map((g) => g.title)
                              .join(" / ")
                          : "")
                      }
                      onClick={() => (node === o.id ? open(scope || "") : inspect(o.id))}
                    >
                      <i />
                      <span>{name}</span>
                    </button>
                  );
                })}
              </div>
            );
          })}
        </div>
      </div>
      <div className="arch-key">
        {wire ? (
          <strong>{label(wire)}</strong>
        ) : active && !highlight && !node ? (
          <>
            <button className="arch-active" onClick={reset}>
              {active.title}
              <X size={14} />
            </button>
            <span>
              {tr(
                `${active.ids.size} 类对象 · ${internal} 条内部关系 · ${external} 条外部关系`,
                `${active.ids.size} types · ${internal} internal · ${external} external`,
              )}
            </span>
            <button onClick={zoomRegion}>
              <Focus size={15} />
              {tr("放大视图", "Zoom to view")}
            </button>
          </>
        ) : (
          <>
            {focusedObject ? (
              <strong>
                {businessName(focusedObject)} ·{" "}
                {tr(`${shown.length} 条直接关系`, `${shown.length} direct relations`)}
              </strong>
            ) : highlight ? (
              <span>
                {tr(
                  `已显示 ${shown.length} / ${wires.length} 条关系`,
                  `Showing ${shown.length} of ${wires.length} relations`,
                )}
              </span>
            ) : null}
            {!highlight && crossCount > 0 && (
              <span>{tr(`${crossCount} 条跨视图关系`, `${crossCount} cross-view links`)}</span>
            )}
            {!highlight && !node && (
              <span>
                {wires.length
                  ? tr("选择对象查看直接关系", "Select an object to see its connections")
                  : tr("暂无对象关系", "No object relationships yet")}
              </span>
            )}
            {shared && (
              <span>
                <i className="shared" />
                {tr("共用对象", "Shared type")}
              </span>
            )}
          </>
        )}
        <div className="arch-controls">
          <button
            title={tr("缩小", "Zoom out")}
            aria-label={tr("缩小", "Zoom out")}
            disabled={camera.k <= 1}
            onClick={() => zoom(1 / 1.3)}
          >
            <Minus size={16} />
          </button>
          <button
            className="arch-scale"
            title={fitLabel}
            aria-label={tr("重置缩放", "Reset zoom")}
            onClick={() => setCamera(initial)}
          >
            {Math.round(camera.k * 100)}%
          </button>
          <button title={tr("放大", "Zoom in")} aria-label={tr("放大", "Zoom in")} onClick={() => zoom(1.3)}>
            <Plus size={16} />
          </button>
          <button title={fitLabel} aria-label={fitLabel} onClick={reset}>
            <Scan size={16} />
          </button>
          <button title={expandLabel} aria-label={expandLabel} onClick={() => setExpanded(!expanded)}>
            {expanded ? <Minimize size={16} /> : <Maximize size={16} />}
          </button>
        </div>
      </div>
    </>
  );
}
