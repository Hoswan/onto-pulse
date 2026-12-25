import { useEffect, useState } from "react";
import { workspace } from "../api";
import { useI18n } from "../i18n";
import type { LivingClassNode } from "../types";
import { ResultTable } from "./ResultTable";

type Operator = NonNullable<LivingClassNode["operators"]>[number];
type Field = { title?: string; type?: string; description?: string; enum?: unknown[] };
interface Contract {
  found: boolean;
  error?: string;
  description?: string;
  input_schema?: { properties?: Record<string, Field>; required?: string[] };
  query_contract?: { required_inputs?: string[]; sample_params?: Record<string, unknown> };
}
type Page = { ok: boolean; error?: string; rows?: Record<string, unknown>[]; has_more?: boolean; next_offset?: number | null };
const pageSize = 200;

// Discover inputs only after selection. Example values never trigger execution.
export function GraphQueries({ ns, operators }: { ns: string; operators: Operator[] }) {
  const { tr } = useI18n();
  const [selected, setSelected] = useState("");
  const ordered = [...operators].sort((a, b) => a.qualified_name.localeCompare(b.qualified_name));
  const op = ordered.find((o) => o.id === selected) || ordered[0];
  if (!op) return null;
  return (
    <section className="graph-queries">
      <select
        className="input"
        aria-label={tr("选择查询", "Choose query")}
        value={op.id}
        onChange={(event) => setSelected(event.target.value)}
      >
        {ordered.map((o) => (
          <option key={o.id} value={o.id}>
            {o.display_name} · {o.qualified_name}
          </option>
        ))}
      </select>
      <QueryForm key={op.id} ns={ns} name={op.qualified_name} />
    </section>
  );
}

function QueryForm({ ns, name }: { ns: string; name: string }) {
  const { tr } = useI18n();
  const [contract, setContract] = useState<Contract>();
  const [inputs, setInputs] = useState<Record<string, string>>({});
  const [page, setPage] = useState<Page>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    workspace<Contract>(ns, "schema/operator/" + encodeURIComponent(name))
      .then((c) => {
        if (active) setContract(c);
      })
      .catch((err) => {
        if (active) setError(String(err));
      });
    return () => {
      active = false;
    };
  }, [ns, name]);
  const fields = contract?.input_schema?.properties || {};
  const required = new Set([
    ...(contract?.input_schema?.required || []),
    ...(contract?.query_contract?.required_inputs || []),
  ]);
  const samples = contract?.query_contract?.sample_params || {};
  const keys = [...new Set([...Object.keys(fields), ...required])];
  const update = (next: Record<string, string>) => {
    setInputs(next);
    setPage(undefined);
    setError("");
  };
  async function run(start: number) {
    setBusy(true);
    setError("");
    try {
      const params = Object.fromEntries(
        keys
          .filter((key) => inputs[key]?.trim())
          .map((key) => {
            const value = inputs[key];
            const type = fields[key]?.type;
            if (type === "integer" || type === "number") return [key, Number(value)];
            if (type === "boolean") return [key, value === "true"];
            if (type === "object" || type === "array") return [key, JSON.parse(value)];
            return [key, value];
          }),
      );
      const res = await workspace<Page>(ns, "query/operator", {
        operator: name,
        params,
        limit: pageSize,
        offset: start,
      });
      if (!res.ok || !Array.isArray(res.rows))
        throw Error(res.error || tr("查询未返回结果。", "Query failed."));
      setPage(start ? { ...res, rows: [...(page?.rows ?? []), ...res.rows] } : res);
    } catch (err) {
      if (!start) setPage(undefined);
      setError(String(err));
    } finally {
      setBusy(false);
    }
  }
  if (!contract?.found)
    return (
      <p role="status">{error || contract?.error || tr("正在读取查询参数…", "Loading query inputs…")}</p>
    );
  return (
    <>
      <p>{contract.description}</p>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void run(0);
        }}
      >
        {keys.map((key) => {
          const field = fields[key];
          const options = field?.enum || (field?.type === "boolean" ? [true, false] : undefined);
          const props = {
            className: "input",
            value: inputs[key] || "",
            required: required.has(key),
            disabled: busy,
            onChange: (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) =>
              update({ ...inputs, [key]: e.target.value }),
          };
          return (
            <label key={key}>
              {field?.title || key}
              {required.has(key) ? " *" : ""}
              {options ? (
                <select {...props}>
                  <option value="" />
                  {options.map((o) => (
                    <option key={String(o)}>{String(o)}</option>
                  ))}
                </select>
              ) : (
                <input
                  {...props}
                  type={field?.type === "integer" || field?.type === "number" ? "number" : "text"}
                  step={field?.type === "integer" ? 1 : "any"}
                  placeholder={field?.description || key}
                />
              )}
            </label>
          );
        })}
        {keys.some((k) => Object.hasOwn(samples, k)) && (
          <button
            type="button"
            disabled={busy}
            onClick={() =>
              update(
                Object.fromEntries(
                  Object.entries(samples).map(([key, value]) => [
                    key,
                    typeof value === "string" ? value : JSON.stringify(value),
                  ]),
                ),
              )
            }
          >
            {tr("填入示例参数", "Use example values")}
          </button>
        )}
        <button type="submit" disabled={busy} className="atlas-primary">
          {busy ? tr("查询中…", "Running…") : tr("运行查询", "Run query")}
        </button>
      </form>
      {error && <p role="alert">{error}</p>}
      {page?.rows && (
        <>
          {page.has_more && page.next_offset != null && (
            <nav>
              {tr(
                `已加载 ${page.rows.length} 条，筛选与导出仅包含已加载记录`,
                `${page.rows.length} loaded. Filters and exports apply to loaded records only.`,
              )}
              <button disabled={busy} onClick={() => void run(page.next_offset!)}>
                {tr("加载更多", "Load more")}
              </button>
            </nav>
          )}
          {page.rows.length ? (
            <ResultTable rows={page.rows} evidence={[name]} varyingFirst />
          ) : (
            <p role="status">{tr("没有匹配的记录。", "No matching records.")}</p>
          )}
        </>
      )}
    </>
  );
}
