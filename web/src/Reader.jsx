import React, { memo, useEffect, useId, useRef } from 'react';
import { Button } from '@base-ui/react/button';
import { Collapsible } from '@base-ui/react/collapsible';
import { ChevronRight } from 'lucide-react';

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
const citationTrail = new RegExp(String.raw`(?:\s+\[\[Transcripts\/[a-z0-9-]+#\^s\d+\|${clock}\]\]){3,}\s*$`);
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

function SourcesTrigger({ children, describedBy }) {
  return <Collapsible.Trigger className="sources-trigger" aria-describedby={describedBy}>
    <ChevronRight size={14} strokeWidth={1.8} aria-hidden="true" />{children}
  </Collapsible.Trigger>;
}

function NotePoint({ point, groupCitations, onAction }) {
  const trail = groupCitations && citationTrail.exec(point);
  if (!trail) return <Inline text={point} onAction={onAction} />;
  const links = trail[0].trim().split(/\s+/);
  return <>
    <Inline text={point.slice(0, trail.index)} onAction={onAction} />
    <Collapsible.Root className="note-citations">
      <SourcesTrigger>{links.length} timestamps</SourcesTrigger>
      <Collapsible.Panel className="timestamps-panel">
        {links.map((link, i) => <Inline key={i} text={link} onAction={onAction} />)}
      </Collapsible.Panel>
    </Collapsible.Root>
  </>;
}

// Both generations of evidence-backed notes use these rows from the exporter-aware reader.
function Remark({ rows, onAction }) {
  const heading = useId();
  const kind = rows[0][0];
  const statement = rows.find(([, style]) => style === 'remark-statement')[0];
  const details = [];
  const passages = [];
  for (let i = 1; i < rows.length; i++) {
    const [text, style] = rows[i];
    if (style === 'remark-quote') {
      passages.push({ quote: text, source: rows[i + 1][0] });
      i++;
    } else if (style === 'remark-scope' || style === 'remark-study') {
      const split = text.indexOf(' — ');
      const label = style === 'remark-study' ? 'Study note' : text.slice(0, split);
      details.push(<p key={style} className="remark-detail">
        {split !== -1 && <strong>{label} </strong>}
        <Inline text={split === -1 ? text : text.slice(split + 3)} onAction={onAction} />
      </p>);
    }
  }
  return <section className="lecture-remark" aria-labelledby={heading}>
    <h2 id={heading} className="remark-statement"><Inline text={statement} onAction={onAction} /></h2>
    {details}
    <Collapsible.Root className="remark-disclosure">
      <div className="remark-tools">
        <span className="remark-kind">{kind}</span>
        <SourcesTrigger describedBy={heading}>{passages.length} source {passages.length === 1 ? 'passage' : 'passages'}</SourcesTrigger>
      </div>
      <Collapsible.Panel className="passages-panel">
        {passages.map(({ quote, source }, i) => <figure key={i} className="remark-evidence">
          <blockquote><q><Inline text={quote} onAction={onAction} /></q></blockquote>
          <figcaption><Inline text={source} onAction={onAction} /></figcaption>
        </figure>)}
      </Collapsible.Panel>
    </Collapsible.Root>
  </section>;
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
        <li key={j}><NotePoint point={point} groupCitations={tab === 'Notes' || tab === 'Keynotes'} onAction={onAction} /></li>)}</ul>);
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
