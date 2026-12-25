import { Fragment, type ReactNode } from "react";

interface Props {
  content: string;
  className?: string;
  compact?: boolean;
}

/** Avoid repeating the document header without editing the stored Markdown. */
export function articleText(title: string, summary: string, markdown: string) {
  const source = markdown.replace(/\r\n/g, "\n").trimStart();
  const heading = source.match(/^#\s+([^\n]+)\n/);
  const body = heading?.[1].trim() === title.trim() ? source.slice(heading[0].length).trimStart() : source;
  const intro = body.split(/\n\s*\n/, 1)[0];
  // A plain-language abstract may omit the inline identifiers kept in the full text.
  const plain = (s: string) => s.replace(/（`[\w.]+`）/g, "").replace(/\s+/g, " ").trim();
  // Extracted summaries may repeat just the opening sentences of a longer paragraph.
  return { body, summary: plain(intro).startsWith(plain(summary)) ? "" : summary };
}

function renderInline(text: string, keyPrefix: string): ReactNode[] {
  const tokens = text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g);
  return tokens.map((tok, i) => {
    const key = `${keyPrefix}-${i}`;
    if (tok.startsWith("**") && tok.endsWith("**") && tok.length > 4) {
      return (
        <strong key={key} className="md-strong">
          {tok.slice(2, -2)}
        </strong>
      );
    }
    if (tok.startsWith("`") && tok.endsWith("`") && tok.length > 2) {
      return (
        <code key={key} className="md-inline-code">
          {tok.slice(1, -1)}
        </code>
      );
    }
    return <Fragment key={key}>{tok}</Fragment>;
  });
}

/**
 * Lightweight, XSS-safe Markdown renderer for Concept Wikis, object descriptions,
 * and Review Copilot responses (handles headings, lists, fenced code, inline code, bold).
 */
export function MarkdownText({ content, className = "", compact = false }: Props) {
  if (!content || !content.trim()) return null;

  const lines = content.replace(/\r\n/g, "\n").split("\n");
  const blocks: ReactNode[] = [];
  let i = 0;

  while (i < lines.length) {
    const rawLine = lines[i];
    const trimmed = rawLine.trim();

    if (!trimmed) {
      i += 1;
      continue;
    }

    // Fenced code block
    const fence = trimmed.match(/^(`{3,}|~{3,})/)?.[1];
    if (fence) {
      const closing = new RegExp(`^${fence[0]}{${fence.length},}$`);
      const codeLines: string[] = [];
      i += 1;
      while (i < lines.length && !closing.test(lines[i].trim())) {
        codeLines.push(lines[i]);
        i += 1;
      }
      if (i < lines.length) i += 1; // skip closing fence
      blocks.push(
        <pre key={`code-${i}`} className="md-code-block mono">
          <code>{codeLines.join("\n")}</code>
        </pre>,
      );
      continue;
    }

    // Headings (#, ##, ###, ####)
    const headingMatch = trimmed.match(/^(#{1,4})\s+(.+)$/);
    if (headingMatch) {
      const level = headingMatch[1].length;
      const body = headingMatch[2].replace(/[✅❌🔍⚠️🚀✨💡📊🔥]/g, "").trim();
      blocks.push(
        <div key={`h-${i}`} className={`md-heading md-h${level}`}>
          {renderInline(body, `h-${i}`)}
        </div>,
      );
      i += 1;
      continue;
    }

    // Blockquote
    if (trimmed.startsWith(">")) {
      const quoteLines: string[] = [];
      while (i < lines.length && lines[i].trim().startsWith(">")) {
        quoteLines.push(lines[i].trim().replace(/^>\s?/, ""));
        i += 1;
      }
      blocks.push(
        <blockquote key={`q-${i}`} className="md-quote">
          {renderInline(quoteLines.join(" "), `q-${i}`)}
        </blockquote>,
      );
      continue;
    }

    // Unordered or ordered list
    if (/^(?:[-*•]|\d+\.)\s+/.test(trimmed)) {
      const ordered = /^\d+\.\s+/.test(trimmed);
      const listItems: string[] = [];
      while (i < lines.length && /^(?:[-*•]|\d+\.)\s+/.test(lines[i].trim())) {
        listItems.push(
          lines[i]
            .trim()
            .replace(/^(?:[-*•]|\d+\.)\s+/, "")
            .replace(/[✅❌🔍⚠️🚀✨💡📊🔥]/g, "")
            .trim(),
        );
        i += 1;
      }
      const ListTag = ordered ? "ol" : "ul";
      blocks.push(
        <ListTag key={`list-${i}`} className="md-list">
          {listItems.map((item, idx) => (
            <li key={idx}>{renderInline(item, `li-${i}-${idx}`)}</li>
          ))}
        </ListTag>,
      );
      continue;
    }

    // Horizontal rule
    if (/^[-*_]{3,}$/.test(trimmed)) {
      blocks.push(<hr key={`hr-${i}`} className="md-hr" />);
      i += 1;
      continue;
    }

    // Paragraph (coalesce contiguous plain lines)
    const paraLines: string[] = [];
    while (
      i < lines.length &&
      lines[i].trim() !== "" &&
      !/^(`{3,}|~{3,})/.test(lines[i].trim()) &&
      !/^#{1,4}\s+.+$/.test(lines[i].trim()) &&
      !lines[i].trim().startsWith(">") &&
      !/^(?:[-*•]|\d+\.)\s+/.test(lines[i].trim()) &&
      !/^[-*_]{3,}$/.test(lines[i].trim())
    ) {
      paraLines.push(lines[i].trim().replace(/[✅❌🔍⚠️🚀✨💡📊🔥]/g, ""));
      i += 1;
    }
    blocks.push(
      <p key={`p-${i}`} className="md-p">
        {renderInline(paraLines.join(" "), `p-${i}`)}
      </p>,
    );
  }

  return <div className={`md-body ${compact ? "md-compact" : ""} ${className}`}>{blocks}</div>;
}
