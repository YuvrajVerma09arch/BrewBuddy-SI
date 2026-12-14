import React from 'react';

/**
 * Minimal, safe markdown-lite renderer for LLM answers.
 *
 * Supports the shapes Brew Buddy actually emits: paragraphs, **bold**,
 * *italic*, and "* " / "- " bullet lists. Everything is rendered through
 * React text nodes (no dangerouslySetInnerHTML), so markup in model
 * output can never inject HTML.
 */

const INLINE_RE = /(\*\*[^*]+\*\*|\*[^*\n]+\*)/g;
const BULLET_RE = /^\s*[*•-]\s+(.*)$/;
const HEADING_RE = /^\s*#{1,6}\s+(.*)$/;

function renderInline(text, keyPrefix) {
  return text.split(INLINE_RE).map((part, i) => {
    const key = `${keyPrefix}-${i}`;
    if (part.length > 4 && part.startsWith('**') && part.endsWith('**')) {
      return <strong key={key}>{part.slice(2, -2)}</strong>;
    }
    if (part.length > 2 && part.startsWith('*') && part.endsWith('*')) {
      return <em key={key}>{part.slice(1, -1)}</em>;
    }
    return part;
  });
}

export function MarkdownText({ text }) {
  if (text === null || text === undefined || text === '') {
    return null;
  }

  const lines = String(text).split('\n');
  const blocks = [];
  let paragraph = [];
  let listItems = null;

  const flushParagraph = () => {
    if (paragraph.length > 0) {
      const joined = paragraph.join(' ');
      blocks.push(<p key={`p-${blocks.length}`}>{renderInline(joined, `p${blocks.length}`)}</p>);
      paragraph = [];
    }
  };
  const flushList = () => {
    if (listItems && listItems.length > 0) {
      blocks.push(
        <ul key={`ul-${blocks.length}`}>
          {listItems.map((item, i) => (
            <li key={`li-${blocks.length}-${i}`}>{renderInline(item, `li${blocks.length}-${i}`)}</li>
          ))}
        </ul>
      );
      listItems = null;
    }
  };

  for (const rawLine of lines) {
    const line = rawLine.trimEnd();
    const trimmed = line.trim();

    if (trimmed === '') {
      flushParagraph();
      flushList();
      continue;
    }

    const heading = HEADING_RE.exec(trimmed);
    if (heading) {
      flushParagraph();
      flushList();
      blocks.push(
        <p key={`h-${blocks.length}`} className="md-heading">
          <strong>{renderInline(heading[1], `h${blocks.length}`)}</strong>
        </p>
      );
      continue;
    }

    const bullet = BULLET_RE.exec(trimmed);
    if (bullet) {
      flushParagraph();
      if (!listItems) listItems = [];
      listItems.push(bullet[1]);
      continue;
    }

    flushList();
    paragraph.push(trimmed);
  }
  flushParagraph();
  flushList();

  return <div className="md-text">{blocks}</div>;
}
