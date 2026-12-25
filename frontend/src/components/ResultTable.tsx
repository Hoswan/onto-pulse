import { useMemo, useState } from "react";
import { ChevronDown, ChevronRight, ArrowUpDown, Download } from "lucide-react";
import { useI18n } from "../i18n";
type Row = Record<string, unknown>;
const display = (v: unknown): string =>
  v == null
    ? ""
    : Array.isArray(v)
      ? v.map(display).join(", ")
      : typeof v === "object"
        ? Object.entries(v)
            .map(([k, x]) => k + " " + display(x))
            .join(", ")
        : String(v);
const numeric = (v: unknown) => typeof v === "number" || (typeof v === "string" && /^-?\d+(\.\d+)?$/.test(v));
const labelsZh: Record<string, string> = {
  id: "编号",
  amount: "金额",
  count: "数量",
  status: "状态",
  region: "区域",
  month: "月份",
  tier: "等级",
};
const label = (key: string, lang: "zh" | "en" = "zh") =>
  lang === "zh" && Object.hasOwn(labelsZh, key) ? labelsZh[key] : key;
const escapeXml = (s: string) =>
  s
    .replace(/[\x00-\x08\x0b\x0c\x0e-\x1f]/g, "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;");
async function download(matrix: unknown[][], format: "csv" | "xlsx") {
  let file: Blob;
  if (format === "csv") {
    const csv = matrix
      .map((row) =>
        row
          .map((cell) => {
            const s = display(cell);
            return (
              '"' +
              (typeof cell !== "number" && /^[\s\uFEFF]*[=+\-@＝＋－＠]/.test(s) ? "'" : "") +
              s.replaceAll('"', '""') +
              '"'
            );
          })
          .join(","),
      )
      .join("\r\n");
    file = new Blob(["\ufeff", csv], { type: "text/csv;charset=utf-8" });
  } else {
    const { zipSync, strToU8 } = await import("fflate");
    const main = "http://schemas.openxmlformats.org/spreadsheetml/2006/main";
    const rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships";
    const link = (name: string, target: string) =>
      strToU8(
        `<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="${rel}/${name}" Target="${target}"/></Relationships>`,
      );
    const sheet = matrix
      .map(
        (row) =>
          "<row>" +
          row
            .map((x) =>
              typeof x === "number"
                ? `<c><v>${x}</v></c>`
                : `<c t="inlineStr"><is><t xml:space="preserve">${escapeXml(display(x))}</t></is></c>`,
            )
            .join("") +
          "</row>",
      )
      .join("");
    const zip = zipSync({
      "[Content_Types].xml": strToU8(
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>',
      ),
      "_rels/.rels": link("officeDocument", "xl/workbook.xml"),
      "xl/_rels/workbook.xml.rels": link("worksheet", "worksheets/sheet1.xml"),
      "xl/workbook.xml": strToU8(
        `<workbook xmlns="${main}" xmlns:r="${rel}"><sheets><sheet name="Records" sheetId="1" r:id="rId1"/></sheets></workbook>`,
      ),
      "xl/worksheets/sheet1.xml": strToU8(
        `<worksheet xmlns="${main}"><sheetData>${sheet}</sheetData></worksheet>`,
      ),
    });
    file = new Blob([new Uint8Array(zip)], {
      type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    });
  }
  const a = document.createElement("a");
  a.href = URL.createObjectURL(file);
  a.download = "records." + format;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 30000);
}
const size = 20;
export function ResultTable({
  rows,
  evidence = [],
  lineage,
  varyingFirst = false,
}: {
  rows: Row[];
  varyingFirst?: boolean;
  evidence?: string[];
  lineage?: (row: Row) => string[];
}) {
  const { lang, tr } = useI18n();
  const [search, setSearch] = useState("");
  const [column, sort] = useState("");
  const [direction, setDirection] = useState(1);
  const [page, setPage] = useState(0);
  const [selected, select] = useState<Row>();
  const cols = useMemo(() => {
    const keys = [...new Set(rows.flatMap((r) => Object.keys(r)))];
    if (!varyingFirst || rows.length < 2) return keys;
    // Keep fields that distinguish records in sight when rows repeat the same context.
    const changing = new Set(keys.filter((k) => rows.some((r) => display(r[k]) !== display(rows[0][k]))));
    return keys.sort((a, b) => Number(changing.has(b)) - Number(changing.has(a)));
  }, [rows, varyingFirst]);
  const filtered = useMemo(() => {
    const list = rows.filter((row) =>
      Object.values(row).some((v) => display(v).toLowerCase().includes(search.trim().toLowerCase())),
    );
    if (column)
      list.sort(
        (a, b) =>
          direction *
          (numeric(a[column]) && numeric(b[column])
            ? Number(a[column]) - Number(b[column])
            : display(a[column]).localeCompare(display(b[column]), lang, { numeric: true })),
      );
    return list;
  }, [column, search, direction, rows, lang]);
  const start = Math.min(page, Math.max(0, Math.ceil(filtered.length / size) - 1)) * size;
  return (
    <div className="records">
      <div className="record-tools">
        <strong>{tr(`明细 · ${filtered.length} 条`, `Records · ${filtered.length}`)}</strong>
        <input
          type="search"
          placeholder={tr("筛选明细", "Filter records")}
          aria-label={tr("筛选明细", "Filter records")}
          value={search}
          onChange={(e) => {
            setSearch(e.target.value);
            setPage(0);
            select(undefined);
          }}
        />
        {(["csv", "xlsx"] as const).map((format) => (
          <button
            key={format}
            disabled={!filtered.length}
            className="btn"
            onClick={() => void download([cols, ...filtered.map((r) => cols.map((c) => r[c]))], format)}
          >
            <Download size={14} />
            {format === "csv" ? "CSV" : "Excel"}
          </button>
        ))}
      </div>
      <div className="table-scroll">
        <table>
          <thead>
            <tr>
              <th aria-label={tr("展开明细", "Expand row")} />
              {cols.map((c) => (
                <th
                  key={c}
                  className={numeric(rows[0]?.[c]) ? "num" : ""}
                  aria-sort={column === c ? (direction > 0 ? "ascending" : "descending") : "none"}
                >
                  <button
                    title={c}
                    onClick={() => {
                      sort(c);
                      setDirection(column === c ? -direction : 1);
                      setPage(0);
                    }}
                  >
                    {label(c, lang)}
                    {column === c ? direction > 0 ? " ↑" : " ↓" : <ArrowUpDown size={12} />}
                  </button>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {filtered.slice(start, start + size).map((r, i) => (
              <tr
                key={i}
                className={r === selected ? "selected" : ""}
                onClick={() => select(r === selected ? undefined : r)}
              >
                <td>
                  <button
                    aria-expanded={r === selected}
                    aria-label={tr(`查看第 ${start + i + 1} 行依据`, `Inspect row ${start + i + 1}`)}
                  >
                    {r === selected ? <ChevronDown size={16} /> : <ChevronRight size={16} />}
                  </button>
                </td>
                {cols.map((c) => (
                  <td className={numeric(r[c]) ? "num" : ""} key={c}>
                    {display(r[c]) || "—"}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {!filtered.length && <p>{tr("没有符合条件的记录。", "No matching records.")}</p>}
      {filtered.length > size && (
        <div className="record-tools">
          <span>
            {start + 1}–{Math.min(start + size, filtered.length)} / {filtered.length}
          </span>
          <button className="btn" disabled={!start} onClick={() => setPage(start / size - 1)}>
            {tr("上一页", "Prev")}
          </button>
          <button
            className="btn"
            disabled={start + size >= filtered.length}
            onClick={() => setPage(start / size + 1)}
          >
            {tr("下一页", "Next")}
          </button>
        </div>
      )}
      {selected && rows.includes(selected) && (
        <section className="record-evidence">
          <strong>{tr("记录与关联字段", "Record Details")}</strong>
          <dl>
            {cols.map((k) => (
              <div key={k}>
                <dt>{label(k, lang)}</dt>
                <dd>{display(selected[k]) || "—"}</dd>
              </div>
            ))}
          </dl>
          {lineage?.(selected).map((line, i) => (
            <p key={i}>{line}</p>
          ))}
          {evidence.length > 0 && (
            <>
              <strong>{tr("本次计算依据", "Computation Evidence")}</strong>
              {evidence.map((s, i) => (
                <p key={i}>{s}</p>
              ))}
            </>
          )}
        </section>
      )}
    </div>
  );
}
