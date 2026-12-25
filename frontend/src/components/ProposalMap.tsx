import { useState } from "react";
import { useI18n } from "../i18n";
import type { ChangesetDetail, OntologyViewInfo } from "../types";
import { withinView, type MapLink, type MapObject } from "../utils/businessViews";
import { Architecture, useMapViews } from "./Architecture";

// A preview uses only non-rejected items from the active proposal.
// No draft objects are added to published catalogs or query endpoints.
export function ProposalMap({
  workspaceName,
  detail,
  views,
  review,
}: {
  workspaceName: string;
  detail: ChangesetDetail;
  views: OntologyViewInfo[];
  review: () => void;
}) {
  const { tr } = useI18n();
  const [focus, setFocus] = useState<{ kind: "group" | "object" | "relation"; id: string }>();
  const items = detail.items.filter((i) => i.decision_status !== "rejected");
  const objects: MapObject[] = items
    .filter((i) => i.entity_kind === "class")
    .map((i) => ({
      id: String(i.payload_json.name),
      name: String(i.payload_json.name),
      display_name: String(i.payload_json.display_name || i.payload_json.name),
      domain_tag: String(i.payload_json.domain_tag || i.domain_tag || ""),
      drift_status: "healthy",
    }));
  const byId = new Map(objects.map((o) => [o.id, o]));
  const edges: MapLink[] = items
    .filter((i) => i.entity_kind === "relation")
    .map((i) => {
      const p = i.payload_json;
      const spec = (p.resolution_spec || p.resolution_spec_json) as
        { display_name?: string; display_name_en?: string } | undefined;
      return {
        id: i.id,
        source: String(p.source_class_name),
        target: String(p.target_class_name),
        kind: "relation" as const,
        label: String(p.name),
        display_name: spec?.display_name,
        display_name_en: spec?.display_name_en,
      };
    })
    .filter((e) => byId.has(e.source) && byId.has(e.target));
  const selection = useMapViews(objects, edges, views);
  const center = focus?.kind === "object" ? byId.get(focus.id) : undefined;
  const view = selection.groups.find((v) => focus?.kind === "group" && v.key === focus.id);
  const shown = edges.filter((e) => {
    if (view)
      return withinView(e, view) || (!view.view && (view.ids.has(e.source) || view.ids.has(e.target)));
    if (focus?.kind === "relation") return e.id === focus.id;
    return e.source === center?.id || e.target === center?.id;
  });
  const inspect = (id: string) => setFocus({ kind: "object", id });
  return (
    <>
      <div className="case-top">
        <div>
          <div className="atlas-kicker">{tr("提案草稿", "Draft proposal")}</div>
          <h1>{workspaceName}</h1>
          <p>
            {tr(
              `${selection.summary} · ${selection.objects.length} 类对象 · ${selection.edges.length} 条关系`,
              `${selection.summary} · ${selection.objects.length} types · ${selection.edges.length} relations`,
            )}
          </p>
        </div>
        <button className="btn btn-primary" onClick={review}>
          {tr("核对发布清单", "Review release")}
        </button>
      </div>
      <Architecture
        selection={selection}
        scope={view?.key}
        focus={center?.id}
        edgeFocus={focus?.kind === "relation" ? focus.id : null}
        open={(scope) => setFocus(scope ? { kind: "group", id: scope } : undefined)}
        inspect={inspect}
        inspectEdge={(id) => setFocus({ kind: "relation", id })}
      />
      {focus && (
        <section className="draft-links" key={focus.kind + focus.id}>
          <div className="case-top">
            <strong>{view?.title || center?.display_name || tr("拟发布的关系", "Proposed relation")}</strong>
            <button className="task-link" onClick={() => setFocus(undefined)}>
              {tr("收起", "Collapse")}
            </button>
          </div>
          {view && <p>{view.description}</p>}
          {view && (
            <div className="atlas-picker">
              {[...view.ids].map((id) => (
                <button key={id} onClick={() => inspect(id)}>
                  {byId.get(id)?.display_name}
                </button>
              ))}
            </div>
          )}
          {shown.map((e) => (
            <div key={e.id}>
              <button onClick={() => inspect(e.source)}>{byId.get(e.source)?.display_name}</button>
              <span>{e.display_name || e.label} →</span>
              <button onClick={() => inspect(e.target)}>{byId.get(e.target)?.display_name}</button>
            </div>
          ))}
          {!shown.length && <p>{tr("未找到拟发布的关系。", "No proposed relations.")}</p>}
        </section>
      )}
    </>
  );
}
