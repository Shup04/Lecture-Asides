import { Button } from '@base-ui/react/button';
import { Dialog } from '@base-ui/react/dialog';
import { Menu } from '@base-ui/react/menu';
import { Slider } from '@base-ui/react/slider';
import { Pause, Play, X } from 'lucide-react';
import { useState } from 'react';

export function Action({ children, icon: Icon, kind = 'plain', label, ...props }) {
  return <Button className={'action ' + kind} aria-label={label} title={label} {...props}>
    {Icon && <Icon aria-hidden="true" size={17} strokeWidth={1.65} />}{children}
  </Button>;
}

export function ActionMenu({ label, icon: Icon, children, text, align = 'end', className = 'action icon' }) {
  return <Menu.Root>
    <Menu.Trigger className={className} aria-label={label} title={label}>
      {Icon && <Icon size={17} strokeWidth={1.65} aria-hidden="true" />}{text}
    </Menu.Trigger>
    <Menu.Portal><Menu.Positioner className="z-50" sideOffset={5} align={align}>
      <Menu.Popup className="popup">{children}</Menu.Popup>
    </Menu.Positioner></Menu.Portal>
  </Menu.Root>;
}

export function Item({ onClick, children, disabled }) {
  return <Menu.Item onClick={onClick} disabled={disabled} className="menu-item">{children}</Menu.Item>;
}
export const Rule = () => <Menu.Separator className="menu-rule" />;

export function Modal({ title, onClose, children }) {
  return <Dialog.Root open onOpenChange={(open) => { if (!open) onClose(); }}>
    <Dialog.Portal><Dialog.Backdrop className="backdrop" />
      <Dialog.Popup className="dialog">
        <header className="flex items-center justify-between gap-3">
          <Dialog.Title className="dialog-title">{title}</Dialog.Title>
          <Dialog.Close className="action icon" aria-label="Close"><X size={18} /></Dialog.Close>
        </header>
        {children}
      </Dialog.Popup>
    </Dialog.Portal>
  </Dialog.Root>;
}

export function clock(seconds) {
  const n = Math.max(0, Math.floor(seconds || 0)), hours = Math.floor(n / 3600);
  return (hours ? hours + ':' : '') + String(Math.floor(n / 60) % 60).padStart(hours ? 2 : 1, '0') + ':' + String(n % 60).padStart(2, '0');
}

export function Transport({ player, onAction }) {
  const [drag, setDrag] = useState(null);
  const value = Math.min(player.duration, drag ?? player.position);
  return <footer className="transport" aria-label="Lecture recording">
    <div className="transport-inner">
      <Action kind="play-button" label={player.playing ? 'Pause recording' : 'Play recording'}
        icon={player.playing ? Pause : Play} onClick={() => onAction('play')} />
      <span className="time">{clock(value)}</span>
      <Slider.Root className="flex-1 min-w-0" min={0} max={player.duration} step={0.1}
        value={value} onValueChange={setDrag}
        onValueCommitted={(seconds) => { setDrag(null); onAction('seek', { seconds }); }}>
        <Slider.Control className="seek-control"><Slider.Track className="seek-track">
          <Slider.Indicator className="seek-indicator" /><Slider.Thumb className="seek-thumb" aria-label="Recording position"
            getAriaValueText={(seconds) => clock(seconds)} />
        </Slider.Track></Slider.Control>
      </Slider.Root>
      <span className="time">{clock(player.duration)}</span>
    </div>
  </footer>;
}
