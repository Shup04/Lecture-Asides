import React, { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { Tabs } from '@base-ui/react/tabs';
import { Dialog } from '@base-ui/react/dialog';
import { BookOpenText, ChevronDown, CircleStop, Ellipsis, FolderOpen, LibraryBig,
  ListMusic, Menu as MenuIcon, Mic, NotebookPen, Plus, Settings2, X, Bookmark, PanelsTopLeft } from 'lucide-react';
import { Action, ActionMenu, Item, Rule, Transport } from './controls';
import { WorkspaceForm } from './forms';
import Reader from './Reader';

const sections = { Remarks: 'Remarks', Keynotes: 'Keynotes', Notes: 'Full notes', Transcripts: 'Transcript' };
const busyJobs = ['queued', 'running', 'cancelling'];

function applyTheme(theme) {
  const root = document.documentElement;
  if (!theme?.colors) return;
  root.style.colorScheme = theme.scheme;
  for (const token of ['paper', 'rail', 'ink', 'muted', 'line', 'accent', 'accentInk', 'soft', 'surface']) {
    const color = theme.colors[token];
    if (/^#[0-9a-f]{6}$/i.test(color)) root.style.setProperty('--' + token, color);
  }
}

function dateLabel(value, short = false) {
  if (!/^\d{4}-\d\d-\d\d$/.test(value)) return value;
  return new Date(value + 'T12:00:00').toLocaleDateString(undefined,
    short ? { month: 'short', day: 'numeric' } : { month: 'long', day: 'numeric', year: 'numeric' });
}

function Sidebar({ state, onAction, form, dismiss }) {
  const [search, setSearch] = useState('');
  const visible = state.lectures.filter(row => (state.folderFilter == null || row.folder === state.folderFilter));
  const searchable = visible.length > 7;
  const rows = !searchable || !search.trim() ? visible : visible.filter(row =>
    (row.title + ' ' + row.course).toLowerCase().includes(search.toLowerCase().trim()));
  function dispatch(action, data) { dismiss(); onAction(action, data); }
  function openForm(mode) { dismiss(); form(mode); }
  return <div className="rail-inner">
    <div className="brand"><span className="brand-mark"><NotebookPen size={21} strokeWidth={1.55} /></span><span>Lecture Asides</span></div>
    <Action kind="record-button" icon={state.recording ? CircleStop : Mic}
      disabled={state.captureBusy} onClick={() => state.recording ? dispatch('record') : openForm('record')}>
      {state.recording ? 'Stop recording' : 'Record lecture'}
    </Action>
    <div className="rail-header">
      <ActionMenu label="Filter library by folder" className="folder-trigger" align="start" icon={LibraryBig}
        text={<><span>{state.folderFilter == null ? 'All lectures' : state.folderFilter || 'Unfiled'}</span><ChevronDown size={13} /></>}>
        <Item onClick={() => onAction('filterFolder', { folder: null })}>All lectures</Item>
        <Item onClick={() => onAction('filterFolder', { folder: '' })}>Unfiled</Item>
        {state.folders.map(folder => <Item key={folder} onClick={() => onAction('filterFolder', { folder })}>{folder}</Item>)}
      </ActionMenu>
      <ActionMenu icon={Plus} label="Add to library">
        <Item disabled={state.busy} onClick={() => openForm('newLecture')}>New lecture</Item>
        <Item disabled={state.workBusy} onClick={() => dispatch('import')}>Import recording</Item>
        <Item onClick={() => openForm('newFolder')}>New folder</Item>
        {state.lectures.length > 0 && <><Rule /><Item disabled={state.busy} onClick={() => dispatch('sample')}>Open sample lecture</Item></>}
      </ActionMenu>
    </div>
    {searchable && <input className="library-search input" aria-label="Search lectures" type="search" placeholder="Find a lecture…" value={search} onChange={e => setSearch(e.target.value)} />}
    <nav className="lecture-list min-h-0 flex-1 overflow-y-auto" aria-label="Lectures">
      {rows.map(row => <button key={row.id} className="lecture-row" aria-current={state.selected === row.id ? 'page' : undefined}
        onClick={() => dispatch('select', { id: row.id })}>
        <BookOpenText size={17} strokeWidth={1.5} aria-hidden="true" />
        <span className="min-w-0"><span className="row-title">{row.title}</span>
          <span className="row-date">{row.status === 'recording' ? 'Recording' : row.course || dateLabel(row.date, true)}</span>
        </span>
      </button>)}
      {searchable && rows.length === 0 && <p className="rail-empty">No matching lectures</p>}
    </nav>
    <div className="rail-end">
      <Action kind="rail-command" icon={ListMusic} onClick={() => dispatch('queue')}>Transcription queue</Action>
      <div className="vault-bar">
        <Action kind="vault-action" icon={FolderOpen} label={'Open vault folder: ' + state.vaultName} onClick={() => dispatch('openVault')}>
          <span className="truncate">Open vault</span>
        </Action>
        <Action kind="icon" icon={Settings2} label="Settings" onClick={() => openForm('settings')} />
      </div>
    </div>
  </div>;
}

function EmptyLibrary({ state, form, act }) {
  return <div className="empty-page">
    <BookOpenText className="empty-icon" strokeWidth={1.2} size={37} aria-hidden="true" />
    <h1>{state.folderFilter == null ? 'Your first lecture' : 'This folder is empty'}</h1>
    <p>Keep the recording, slides, and notes for a class together.</p>
    <div className="flex flex-wrap items-center gap-2">
      <Action kind="primary" icon={Plus} disabled={state.busy} onClick={() => form('newLecture')}>New lecture</Action>
      {state.folderFilter == null && <Action kind="secondary" disabled={state.busy} onClick={() => act('sample')}>Open sample lecture</Action>}
    </div>
  </div>;
}

function LectureTools({ state, row, act, form }) {
  return <ActionMenu icon={Ellipsis} label="Lecture actions">
    {state.canOpenObsidian && <Item onClick={() => act('obsidian')}>Open in Obsidian</Item>}
    {state.canCopyObsidian && <Item onClick={() => act('copyObsidian')}>Copy Obsidian link</Item>}
    {(state.canOpenObsidian || state.canCopyObsidian) && <Rule />}
    <Item onClick={() => form('moveLecture')}>Move to folder</Item>
    {!row.course && <Item onClick={() => act('course')}>Add course</Item>}
    {row.course && <Item onClick={() => act('changes')}>Course changes</Item>}
    {row.hasTranscript && !state.hasDeletedTranscript && <Item onClick={() => act('speakers')}>Edit speaker names</Item>}
    {state.hasMarkers && <Item onClick={() => act('markers')}>Marked moments</Item>}
    {row.hasTranscript && !state.hasDeletedTranscript &&
      <><Rule /><Item disabled={state.busy || busyJobs.includes(state.jobStatus)} onClick={() => act('deleteTranscript')}>Delete transcript…</Item></>}
  </ActionMenu>;
}

function EmptyPage({ state, row, act }) {
  let title, action, label;
  if (state.hasDeletedTranscript) [title, action, label] = ['Transcript in trash', 'restoreTranscript', 'Restore transcript'];
  else if (row.status === 'interrupted') [title, action, label] = ['Recording interrupted', 'recover', 'Recover recording'];
  else if (row.status === 'recording') [title, action, label] = ['Recording in progress', 'mark', 'Mark moment'];
  else if (busyJobs.includes(state.jobStatus)) [title, action, label] = ['Transcription in progress', 'queue', 'Open queue'];
  else if (['failed','cancelled'].includes(state.jobStatus) && state.tab === 'Transcripts')
    [title, action, label] = [state.jobStatus === 'failed' ? 'Transcription needs attention' : 'Transcription cancelled', 'retry', 'Retry transcription'];
  else if (!row.hasTranscript) [title, action, label] = ['Recording ready to transcribe', 'transcribe', 'Transcribe recording'];
  else [title, action, label] = ['No ' + sections[state.tab].toLowerCase() + ' yet', 'generate', 'Generate notes'];
  return <div className="pending-page"><h2>{title}</h2>
    {state.jobError && ['failed','cancelled'].includes(state.jobStatus) && <p className="form-help">{state.jobError}</p>}
    <Action kind="secondary" disabled={state.busy} onClick={() => act(action)}>{label}</Action>
  </div>;
}

function SourcePage({ state, act }) {
  return <div className="source-page">
    <h2>{state.materials.length ? 'Materials' : 'Add a source'}</h2>
    {state.materials.length > 0 && <ul>{state.materials.map((m,i) =>
      <li key={i}><span>{m.title}</span><span>{m.pages} {m.pages === 1 ? 'page' : 'pages'}</span></li>)}</ul>}
    <div className="flex gap-2 flex-wrap">
      <Action kind="secondary" icon={PanelsTopLeft} onClick={() => act('materials')}>{state.materials.length ? 'Review materials' : 'Add slides or textbook'}</Action>
      <Action disabled={state.workBusy} onClick={() => act('import')}>Import recording</Action>
    </div>
  </div>;
}

function Workspace({ state, act, submitAction }) {
  const [modal, setModal] = useState(null), [drawer, setDrawer] = useState(false);
  const row = state.lectures.find(l => l.id === state.selected);
  const scroll = useRef(null);
  useLayoutEffect(() => { if (scroll.current) scroll.current.scrollTop = 0; }, [state.selected,state.tab]);
  const props = {state, onAction: act, form: setModal, dismiss: () => setDrawer(false)};
  const title = row?.title;
  let status = state.status;
  if (['Ready','Sample ready',''].includes(status)) status = '';
  return <div className="workspace">
    <aside className="sidebar"><Sidebar {...props} /></aside>
    <Dialog.Root open={drawer} onOpenChange={setDrawer}>
      <Dialog.Portal><Dialog.Backdrop className="backdrop" /><Dialog.Popup className="drawer">
        <Dialog.Title className="sr-only">Lecture library</Dialog.Title>
        <Dialog.Close aria-label="Close library" className="drawer-close action icon"><X size={17}/></Dialog.Close>
        <Sidebar {...props} />
      </Dialog.Popup></Dialog.Portal>
    </Dialog.Root>
    <main className="main-pane">
      {!row && <Action kind="mobile-library empty-toggle" icon={MenuIcon} label="Open library" onClick={() => setDrawer(true)}>Library</Action>}
      {state.progress && <div role="status" className="queue-progress">
        <div><strong>{state.progress.title}</strong><span>{state.progress.phase} · {state.progress.detail}</span></div>
        {state.progress.percent != null && <progress max="100" value={state.progress.percent} />}
        {state.progress.canCancel && <Action onClick={() => act('cancelTranscription',{id:state.progress.id})}>Cancel</Action>}
      </div>}
      {state.recording && row?.id !== state.recording && <div className="recording-line">
        <Mic size={16} /><button onClick={() => act('select',{id:state.recording})}>Recording in progress</button>
        <Action icon={Bookmark} onClick={() => act('mark')}>Mark moment</Action>
      </div>}
      {!row ? <EmptyLibrary state={state} form={setModal} act={act} /> :
        <Tabs.Root className="study" value={state.tab} onValueChange={tab => { if (tab && tab !== state.tab) act('tab', {tab}); }}>
          <div className="study-head"><div className="measure">
            <div className="heading-line">
              <Action kind="mobile-library icon" icon={MenuIcon} label="Open library" onClick={() => setDrawer(true)} />
              <h1>{title}</h1>
              <LectureTools state={state} row={row} act={act} form={setModal} />
            </div>
            <div className="lecture-meta">
              {row.course && <span>{row.course}</span>}
              <time dateTime={row.date}>{dateLabel(row.date)}</time>
            </div>
            {!state.canAttachAudio && <div className="study-nav">
              <Tabs.List className="page-tabs" aria-label="Lecture pages">
                {Object.entries(sections).map(([id,name]) => <Tabs.Tab className="page-tab" value={id} key={id}>{name}</Tabs.Tab>)}
              </Tabs.List>
              <Action kind="materials-link" label="Materials" icon={PanelsTopLeft} onClick={() => act('materials')}>Materials</Action>
            </div>}
          </div></div>
          <div ref={scroll} className="page-scroll">
            <div className="measure">
              {state.canAttachAudio ? <SourcePage state={state} act={act} /> :
                <Tabs.Panel key={state.tab} value={state.tab} className="reading-panel">
                  {state.page != null ? <>
                    <Reader page={state.page} pageRows={state.pageRows} tab={state.tab} onAction={act} focusSegment={state.focusedSegment}/>
                    {state.tab === 'Remarks' && state.materials.length > 0 && !state.hasDeletedTranscript &&
                      <Action kind="secondary related-link" onClick={() => act('matches')}>Find related material</Action>}
                  </> : <EmptyPage state={state} row={row} act={act} />}
                </Tabs.Panel>}
            </div>
          </div>
        </Tabs.Root>}
      {status && <div role="status" className="status-line">{status}</div>}
      {state.player.available && <Transport key={state.selected} player={state.player} onAction={act} />}
    </main>
    {modal && <WorkspaceForm key={modal} mode={modal} state={state} row={row} onAction={act} submitAction={submitAction} onClose={() => setModal(null)} />}
  </div>;
}

function App() {
  const [state, setState] = useState(window.__lectureState);
  const act = useCallback((action, payload = {}) => window.webkit?.messageHandlers?.lecture?.postMessage(JSON.stringify({action,payload})), []);
  const sequence = useRef(0), pending = useRef(new Map());
  const submitAction = useCallback((action, payload) => new Promise((resolve, reject) => {
    const id = String(++sequence.current);
    pending.current.set(id, { resolve, reject });
    window.webkit.messageHandlers.lecture.postMessage(JSON.stringify({ id, action, payload }));
  }), []);
  useEffect(() => {
    window.lectureAck = (id, error) => {
      const request = pending.current.get(id);
      if (!request) return;
      pending.current.delete(id);
      if (error) request.reject(new Error(error));
      else request.resolve();
    };
    window.lectureUpdate = setState;
    if (window.__lectureState) setState(window.__lectureState);
    act('ready');
    return () => { delete window.lectureUpdate; delete window.lectureAck; };
  }, [act]);
  useLayoutEffect(() => applyTheme(state?.theme), [state?.theme]);
  return state ? <Workspace state={state} act={act} submitAction={submitAction} /> : <div className="startup" role="status">Opening library…</div>;
}
createRoot(document.getElementById('root')).render(<App />);
