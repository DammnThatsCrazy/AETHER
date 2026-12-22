import { useRef, useState } from 'react';
import { Choice360Panel } from '@aether-app/features/choice-360';
import { FlightRecorder } from '@aether-app/features/flight-recorder';

/** The Flight Recorder, with Choice 360 beside it while a decision is open. */
export function FlightWorkspace({ sessionRef }: { readonly sessionRef: string | null }) {
  const [open, setOpen] = useState<{ readonly decisionRef: string; readonly asOf: string | null } | null>(null);
  const recorder = useRef<HTMLDivElement>(null);
  const opener = useRef<Element | null>(null);
  const onOpen = (decisionRef: string, asOf: string | null) => {
    opener.current = document.activeElement;
    setOpen({ decisionRef, asOf });
  };
  const onClose = () => {
    setOpen(null);
    // The ruler may have been drawn again since. Its one mark in the tab order holds the same step.
    const back = opener.current?.isConnected && opener.current !== document.body
      ? opener.current : recorder.current?.querySelector('[data-step][tabindex="0"]');
    (back as HTMLElement | SVGElement | null | undefined)?.focus();
  };
  return (
    <div className="flex min-w-0 flex-col gap-4 lg:flex-row lg:items-start">
      <div ref={recorder} className="min-w-0 flex-1">
        <FlightRecorder sessionRef={sessionRef} onOpenDecision={onOpen} />
      </div>
      {open && <Choice360Panel key={`${open.decisionRef}:${open.asOf}`} {...open} onClose={onClose} />}
    </div>
  );
}
