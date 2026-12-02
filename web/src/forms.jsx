import { useState } from 'react';
import { Field } from '@base-ui/react/field';
import { Dialog } from '@base-ui/react/dialog';
import { FolderOpen, RefreshCw, SlidersHorizontal } from 'lucide-react';
import { Action, Modal } from './controls';

function TextField({ label, ...props }) {
  return <Field.Root className="field">
    <Field.Label>{label}</Field.Label><Field.Control {...props} className="input" />
  </Field.Root>;
}

export function WorkspaceForm({ mode, state, row, onAction, submitAction, onClose }) {
  const attached = mode === 'record' && state.canAttachAudio && row;
  const [title, setTitle] = useState(() => mode === 'record' ? 'Lecture · ' + new Date().toLocaleDateString() : '');
  const [course, setCourse] = useState('');
  const [folder, setFolder] = useState(mode === 'moveLecture' ? row?.folder || '' : state.folderFilter || '');
  const [key, setKey] = useState('');
  const [error, setError] = useState(''), [saving, setSaving] = useState(false);
  const modes = {
    newLecture: ['New lecture', 'Create lecture'], newFolder: ['New folder', 'Create folder'],
    moveLecture: ['Move lecture', 'Move'], record: ['Record lecture', 'Start recording'],
    settings: ['Settings', 'Save key'],
  };
  const [heading, submit] = modes[mode];
  const settings = mode === 'settings', isFolder = mode === 'newFolder';
  async function save(event) {
    event.preventDefault();
    if (saving) return;
    setSaving(true);
    setError('');
    try {
      if (settings) await submitAction('setupKey', { key: key.trim() });
      else if (isFolder) await submitAction(mode, { name: title.trim(), folder });
      else if (mode === 'moveLecture') await submitAction(mode, { folder });
      else await submitAction(mode, { title: attached ? row.title : title.trim(), course: attached ? row.course : course.trim(), folder });
      onClose();
    } catch (failure) {
      setError(failure.message);
    } finally {
      setSaving(false);
    }
  }
  function native(action) { onClose(); onAction(action); }
  return <Modal title={heading} onClose={onClose}>
    <form className="form-body" onSubmit={save}>
      {settings ? <>
        <TextField label={state.hasApiKey ? 'Replace OpenAI API key' : 'OpenAI API key'} type="password"
          value={key} onChange={e => setKey(e.target.value)} required autoComplete="off" spellCheck={false} />
        <Dialog.Description className="form-help">The key lasts for this session. Generating notes sends the transcript or selected slide images to your OpenAI account.</Dialog.Description>
      </> : <>
        {attached && <p className="attached-title">{row.title}</p>}
        {mode !== 'moveLecture' && !attached &&
          <TextField label={isFolder ? 'Folder name' : 'Lecture title'} autoFocus value={title} required maxLength={180} onFocus={mode === 'record' ? event => event.target.select() : undefined}
            onChange={e => setTitle(e.target.value)} />}
        {!isFolder && !attached && mode !== 'moveLecture' &&
          <TextField label="Course (optional)" value={course} onChange={e => setCourse(e.target.value)} />}
        {!attached && (state.folders.length > 0 || mode === 'moveLecture') && <label className="field">
          {isFolder ? 'Parent folder' : 'Folder'}
          <select className="input" value={folder} onChange={e => setFolder(e.target.value)}>
            <option value="">{isFolder ? 'Library' : 'Unfiled'}</option>
            {state.folders.map(path => <option key={path}>{path}</option>)}
          </select>
        </label>}
        {mode === 'record' && <div className="mic-line">
          <Action type="button" kind="secondary" onClick={() => onAction('checkMicrophone')} disabled={state.busy}>Check microphone</Action>
          <span role="status">{state.micStatus}</span>
        </div>}
      </>}
      {error && <p role="alert" className="form-help">{error}</p>}
      <div className="flex justify-end">
        <Action type="submit" kind="primary" disabled={saving || (settings ? !key.trim() : (mode === 'record' ? state.captureBusy : state.busy) || (!attached && mode !== 'moveLecture' && !title.trim()))}>{submit}</Action>
      </div>
    </form>
    {settings && <div className="settings-tools">
      <Action icon={SlidersHorizontal} onClick={() => native('setup')}>Recording and transcription tools</Action>
      <Action icon={FolderOpen} disabled={state.busy} onClick={() => native('vault')}>Choose vault</Action>
      <Action icon={RefreshCw} disabled={state.busy} onClick={() => native('sync')}>Sync notes</Action>
    </div>}
  </Modal>;
}
