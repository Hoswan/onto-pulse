import { api } from "../api";
import type { ChangesetSummary } from "../types";

const sampleId = "adventure-works";
const edition = 6;

export function isCurrentSample(change: ChangesetSummary) {
  return change.summary_json.sample === sampleId && change.summary_json.sample_version === edition;
}

function availableName(base: string, names: string[]) {
  if (!names.includes(base)) return base;
  let n = 2;
  while (names.includes(`${base} (${n})`)) n++;
  return `${base} (${n})`;
}

export async function createSampleMiningWorkspace() {
  const spaces = await api.listNamespaces();
  const prefix = sampleId + "-mine-";
  let n = 1;
  while (spaces.some((s) => s.slug === prefix + n)) n++;
  const targetSlug = prefix + n;
  await api.createNamespace(
    targetSlug,
    availableName(
      "AdventureWorks 业务建模",
      spaces.map((s) => s.name),
    ),
  );
  const scan = await api.scanSampleSources(targetSlug);
  return { targetSlug, res: { ...scan, changeset_id: "" } };
}

export async function openSampleWorkspace() {
  const spaces = await api.listNamespaces();
  let targetSlug = sampleId;
  let suffix = edition;
  while (spaces.some((n) => n.slug === targetSlug)) {
    const proposals = await api.listChangesets(targetSlug);
    if (proposals.some((c) => isCurrentSample(c) && ["in_review", "published"].includes(c.status))) break;
    targetSlug = sampleId + "-v" + suffix++;
  }
  if (!spaces.some((n) => n.slug === targetSlug)) {
    await api.createNamespace(
      targetSlug,
      availableName(
        "AdventureWorks 制造集团",
        spaces.map((s) => s.name),
      ),
    );
  }
  return { targetSlug, res: await api.bootstrapDemo(targetSlug) };
}
