import { Bell, Cpu, KeyRound, ScrollText } from "lucide-react";
import { useI18n } from "../i18n";
import type { EvalRun, OntologyInfo } from "../types";
import { AccessAndServingView } from "./AccessAndServingView";
import { ActionInbox } from "./ActionInbox";
import { AlertsCenter } from "./AlertsCenter";
import { GovernanceCenter } from "./GovernanceCenter";

export type SettingsTab = "access" | "runtimes" | "alerts" | "audit";

interface Props {
  namespaceSlug: string;
  activeTab: SettingsTab;
  onSelectTab: (tab: SettingsTab) => void;
  admin: boolean;
  builder: boolean;
  role?: string;
  ontologies: OntologyInfo[];
  evalRuns: EvalRun[];
  pendingCount: number;
  onRefresh: () => Promise<void>;
  onOpenReview: (csId: string) => void;
  onNotify: (msg: string, tone?: "info" | "success" | "error") => void;
}

export function PlatformSettingsView({
  namespaceSlug,
  activeTab,
  onSelectTab,
  admin,
  builder,
  role,
  ontologies,
  evalRuns,
  pendingCount,
  onRefresh,
  onOpenReview,
  onNotify,
}: Props) {
  const { tr } = useI18n();

  const items: Array<{ key: SettingsTab; label: string; icon: typeof KeyRound; visible: boolean }> = [
    { key: "access", label: tr("访问凭证与接入", "Credentials & Setup"), icon: KeyRound, visible: admin },
    { key: "runtimes", label: tr("Agent 运行端", "Agent Runtimes"), icon: Cpu, visible: admin },
    { key: "alerts", label: tr("告警通知", "Alerts"), icon: Bell, visible: admin || builder },
    { key: "audit", label: tr("审计日志", "Audit Log"), icon: ScrollText, visible: admin || role === "steward" },
  ];

  const visibleItems = items.filter((i) => i.visible);
  const effectiveTab = visibleItems.some((i) => i.key === activeTab)
    ? activeTab
    : visibleItems[0]?.key || "alerts";

  return (
    <div className="settings-shell">
      <aside className="settings-nav" aria-label={tr("平台设置导航", "Settings navigation")}>
        <div className="settings-nav-title">{tr("平台设置", "Settings")}</div>
        {visibleItems.map(({ key, label, icon: Icon }) => (
          <button
            key={key}
            type="button"
            className={`settings-nav-item ${effectiveTab === key ? "is-active" : ""}`}
            onClick={() => onSelectTab(key)}
          >
            <Icon size={15} strokeWidth={1.6} />
            <span>{label}</span>
          </button>
        ))}
      </aside>

      <div className="settings-content">
        {effectiveTab === "access" && admin && (
          <AccessAndServingView namespaceSlug={namespaceSlug} embedded onNotify={onNotify} />
        )}
        {effectiveTab === "runtimes" && admin && (
          <GovernanceCenter
            section="settings"
            embedded
            admin={admin}
            builder={builder}
            pendingCount={pendingCount}
            namespaceSlug={namespaceSlug}
            ontologies={ontologies}
            evalRuns={evalRuns}
            onMining={() => {}}
            onDesk={() => {}}
            onOpenReview={onOpenReview}
            onRefresh={onRefresh}
            onBanner={onNotify}
          />
        )}
        {effectiveTab === "alerts" && (
          <AlertsCenter namespaceSlug={namespaceSlug} onNotify={onNotify} />
        )}
        {effectiveTab === "audit" && (
          <ActionInbox key={"audit:" + namespaceSlug} ns={namespaceSlug} audit />
        )}
      </div>
    </div>
  );
}
