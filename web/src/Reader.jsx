import React, { memo, useEffect, useRef } from 'react';
import { Button } from '@base-ui/react/button';
import { Collapsible } from '@base-ui/react/collapsible';

const clock = String.raw`(?:\d{2,}:)?\d{2}:\d{2}`;
const inlinePattern = new RegExp([
  "\\\\(?<escaped>[\\\\`*_\\[\\]|#^~=])",
  String.raw`\[(?<time>${clock})\]\(#audio-time=(?<seek>${clock})\)`,
  String.raw`\[\[Transcripts\/[a-z0-9-]+#\^(?<segment>s\d+)\|(?<label>[^\]\n]+)\]\]`,
  String.raw`\*\*(?<strong>(?:\\.|[^*])+?)\*\*`,
  "`(?<code>[^`\\n]+)`",
].join('|'), 'g');
const turnPattern = new RegExp(
  String.raw`(?:^| · )\[(${clock})\]\(#audio-time=(${clock})\) \*\*((?:\\.|[^*])+?)\*\* — `, 'g',
);
const markerPattern = / \^(s\d+)\s*$/;
const sourceComment = /^<!-- lecture-asides:source:[0-9a-f]{20} -->$/;
const entities = { amp: '&', gt: '>', lt: '<', quot: '"', apos: "'", nbsp: '\u00a0' };

function plain(text) {
  return text.replace(/&(amp|gt|lt|quot|apos|nbsp|#39);/g, (_, entity) => entities[entity] ?? "'");
}

function seconds(value) {
  return value.split(':').reduce((total, part) => total * 60 + Number(part), 0);
}

function PlaybackLink({ time, target = time, onAction }) {
  return <Button className="read-link numeric" title={`Play from ${time}`} aria-label={`Play from ${time}`}
    onClick={() => onAction('seek', { seconds: seconds(target) })}>{time}</Button>;
}

function Inline({ text, onAction }) {
  const parts = [];
  let offset = 0;
  for (const match of text.matchAll(inlinePattern)) {
    const { escaped, time, seek, segment, label, strong, code } = match.groups;
    if (match.index > offset) parts.push(plain(text.slice(offset, match.index)));
    if (escaped) parts.push(escaped);
    else if (seek) parts.push(<PlaybackLink key={match.index} time={time} target={seek} onAction={onAction} />);
    else if (segment) parts.push(
      <Button key={match.index} className={`read-link ${label === 'Transcript' ? '' : 'numeric'}`}
        aria-label={label === 'Transcript' ? 'Read this passage in the transcript' : `Read transcript at ${plain(label)}`}
        onClick={() => onAction('citation', { segment })}>{plain(label)}</Button>,
    );
    else if (strong) parts.push(<strong key={match.index}>{plain(strong.replace(/\\([\\`*_\[\]|#^~=])/g, '$1'))}</strong>);
    else parts.push(<code key={match.index}>{plain(code)}</code>);
    offset = match.index + match[0].length;
  }
  if (offset < text.length) parts.push(plain(text.slice(offset)));
  return parts;
}

function splitTurns(text) {
  const matches = [...text.matchAll(turnPattern)];
  if (!matches.length || matches[0].index !== 0) return null;
  return matches.map((match, i) => ({
    time: match[1], target: match[2], speaker: match[3],
    words: text.slice(match.index + match[0].length, matches[i + 1]?.index),
  }));
}

function Turns({ id, turns, onAction }) {
  return <div className="transcript-passage" data-segment={id} tabIndex={-1}>
    {turns.map((turn, i) => <div className="transcript-turn" key={i}>
      <PlaybackLink time={turn.time} target={turn.target} onAction={onAction} />
      <div>
        <p className="turn-speaker"><Inline text={turn.speaker} onAction={onAction} /></p>
        <p><Inline text={turn.words} onAction={onAction} /></p>
      </div>
    </div>)}
  </div>;
}

// Recognized remark rows come from the same exporter-aware parser as the classic reader.
function Remark({ rows, onAction }) {
  const content = [];
  for (let i = 0; i < rows.length; i++) {
    const [text, style] = rows[i];
    if (style === 'remark-kind') content.push(<h2 className="remark-kind" key={i}>{text}</h2>);
    else if (style === 'remark-quote') {
      const source = rows[i + 1]?.[1] === 'remark-source' ? rows[++i][0] : null;
      content.push(<figure className="remark-evidence" key={i}>
        <blockquote><q><Inline text={text} onAction={onAction} /></q></blockquote>
        {source && <figcaption><Inline text={source} onAction={onAction} /></figcaption>}
      </figure>);
    } else {
      const label = style === 'remark-scope' && text.startsWith('Stated scope — ')
        ? 'Stated scope' : style === 'remark-study' && text.startsWith('Study implication — ') ? 'Study note' : null;
      content.push(<p key={i} className={style}>
        {label && <strong>{label} </strong>}
        <Inline text={label ? text.slice(text.indexOf(' — ') + 3) : text} onAction={onAction} />
      </p>);
    }
  }
  return <section className="lecture-remark">{content}</section>;
}

function Markdown({ rows, tab, onAction }) {
  const blocks = [];
  let i = 0;
  while (i < rows.length) {
    const index = i;
    const [line, style] = rows[i++];
    if (!line.trim() || sourceComment.test(line)) continue;
    if (style === 'remark-kind') {
      while (i < rows.length && rows[i][1] && rows[i][1] !== 'remark-kind') i++;
      blocks.push(<Remark key={index} rows={rows.slice(index, i)} onAction={onAction} />);
      continue;
    }
    if (/^\s*```/.test(line)) {
      const lines = [];
      while (i < rows.length && !/^\s*```/.test(rows[i][0])) lines.push(rows[i++][0]);
      if (i < rows.length) i++;
      blocks.push(<pre key={index}><code>{lines.join('\n')}</code></pre>);
      continue;
    }
    if (tab === 'Transcripts' && line === '## Possible speaker roles') {
      let end = i;
      while (end < rows.length && !/^#+ /.test(rows[end][0])) end++;
      if (rows[end]?.[0] === '## Transcript') {
        blocks.push(<Collapsible.Root className="speaker-roles" key={index}>
          <Collapsible.Trigger className="roles-toggle">
            Possible speaker roles
            <svg width="14" height="14" viewBox="0 0 16 16" aria-hidden="true"><path d="m4 6 4 4 4-4" /></svg>
          </Collapsible.Trigger>
          <Collapsible.Panel><Markdown rows={rows.slice(i, end)} onAction={onAction} /></Collapsible.Panel>
        </Collapsible.Root>);
        i = end;
        continue;
      }
    }
    if (tab === 'Transcripts' && line === '## Transcript' && rows.slice(i).find(([s]) => s.trim())?.[0].match(markerPattern)) continue;

    const marker = line.match(markerPattern);
    const text = marker ? line.slice(0, marker.index) : line;
    const turns = marker && tab === 'Transcripts' ? splitTurns(text) : null;
    if (turns) {
      blocks.push(<Turns key={index} id={marker[1]} turns={turns} onAction={onAction} />);
      continue;
    }
    if (/^[-*] /.test(text) && !marker) {
      const items = [text.slice(2)];
      while (i < rows.length && !rows[i][1] && /^[-*] /.test(rows[i][0]) && !markerPattern.test(rows[i][0])) {
        items.push(rows[i++][0].slice(2));
      }
      blocks.push(<ul className="note-points" key={index}>{items.map((point, j) =>
        <li key={j}><Inline text={point} onAction={onAction} /></li>)}</ul>);
      continue;
    }
    const heading = text.match(/^(#{1,6}) (.+)$/);
    const quote = text.match(/^\s*> (.*)$/);
    const Element = heading ? `h${Math.max(2, heading[1].length)}` : quote ? 'blockquote' : 'p';
    blocks.push(<Element key={index} data-segment={marker?.[1]} tabIndex={marker ? -1 : undefined}>
      <Inline text={heading?.[2] ?? quote?.[1] ?? text} onAction={onAction} />
    </Element>);
  }
  return blocks;
}

function Reader({ page, pageRows, tab, onAction, focusSegment }) {
  const ref = useRef(null);
  const id = focusSegment?.id;
  useEffect(() => {
    if (tab !== 'Transcripts' || !/^s\d+$/.test(id)) return;
    const target = ref.current?.querySelector(`[data-segment="${id}"]`);
    if (!target) return;
    target.dataset.highlighted = '';
    target.focus({ preventScroll: true });
    target.scrollIntoView({ block: 'center' });
    return () => { delete target.dataset.highlighted; };
  }, [id, focusSegment?.nonce, page, tab]);

  if (!page) return null;
  const rows = pageRows ?? page.split(/\r?\n/).map(line => [line, null]);
  return <article ref={ref} className="lecture-reader min-w-0" aria-label={tab === 'Transcripts' ? 'Transcript' : tab}>
    <Markdown rows={rows} tab={tab} onAction={onAction} />
  </article>;
}

// The native playback clock refreshes frequently. The source page changes only on an edit or navigation.
export default memo(Reader, (prev, next) => prev.page === next.page && prev.tab === next.tab
  && prev.onAction === next.onAction && prev.focusSegment?.id === next.focusSegment?.id
  && prev.focusSegment?.nonce === next.focusSegment?.nonce);
