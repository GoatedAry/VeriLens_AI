import { useEffect, useRef, type ReactNode } from 'react';
import {
  ARCHIVE_PLATES,
  LANDING_ASSETS,
  TRANSMISSION_FRAMES,
  type ArchivePlate,
} from './verilensContent';

interface DialogWrapperProps {
  open: boolean;
  onClose: () => void;
  className?: string;
  ariaLabel: string;
  children: ReactNode;
}

function ModalShell({
  open,
  onClose,
  className = '',
  ariaLabel,
  children,
}: DialogWrapperProps) {
  const ref = useRef<HTMLDialogElement | null>(null);

  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (!open) {
      if (dialog.open) dialog.close();
      return;
    }

    const previousOverflow = document.body.style.overflow;
    if (!dialog.open && typeof dialog.showModal === 'function') {
      dialog.showModal();
    }
    document.body.style.overflow = 'hidden';

    return () => {
      document.body.style.overflow = previousOverflow;
    };
  }, [open]);

  return (
    <dialog
      ref={ref}
      className={className}
      aria-label={ariaLabel}
      onClose={onClose}
      onClick={(e) => {
        if (e.target === ref.current) {
          const rect = e.currentTarget.getBoundingClientRect();
          const outside =
            e.clientX < rect.left ||
            e.clientX > rect.right ||
            e.clientY < rect.top ||
            e.clientY > rect.bottom;
          if (outside) onClose();
        }
      }}
    >
      <button
        type="button"
        className="close-dialog"
        aria-label="Close dialog"
        onClick={onClose}
      >
        ×
      </button>
      {children}
    </dialog>
  );
}

interface BriefingModalProps {
  open: boolean;
  frameIndex: number;
  onNext: () => void;
  onClose: () => void;
}

export function BriefingModal({
  open,
  frameIndex,
  onNext,
  onClose,
}: BriefingModalProps) {
  const frame = TRANSMISSION_FRAMES[frameIndex] ?? TRANSMISSION_FRAMES[0];
  const bg =
    frameIndex === 1
      ? LANDING_ASSETS.section02Observatory
      : frameIndex === 2
        ? ARCHIVE_PLATES[1].src
        : ARCHIVE_PLATES[0].src;

  return (
    <ModalShell
      open={open}
      onClose={onClose}
      className="prologue-modal"
      ariaLabel="VeriLens AI Investigation Briefing"
    >
      <div
        className="prologue-backdrop"
        style={{ backgroundImage: `url("${bg}")` }}
        aria-hidden="true"
      />
      <div className="transmission">
        <span className="eyebrow">{frame.kicker}</span>
        <p key={frameIndex} aria-live="polite" className="transmission-line">
          {frame.lines[0]}
          <br />
          {frame.lines[1]}
        </p>
        <span
          className="transmission-count"
          style={{ ['--frame' as string]: frameIndex }}
        >
          {frame.index}
        </span>
        <button type="button" className="text-link" onClick={onNext}>
          {frame.cta}{' '}
          <span>{frameIndex === TRANSMISSION_FRAMES.length - 1 ? '↗' : '→'}</span>
        </button>
      </div>
    </ModalShell>
  );
}

interface LightboxModalProps {
  plate: ArchivePlate | null;
  onClose: () => void;
}

export function LightboxModal({ plate, onClose }: LightboxModalProps) {
  return (
    <ModalShell
      open={Boolean(plate)}
      onClose={onClose}
      className="image-modal"
      ariaLabel={plate?.caption ?? 'Archive image preview'}
    >
      {plate && (
        <>
          <img src={plate.src} alt={plate.alt} />
          <div className="lightbox-caption">
            <span>{plate.plateCode}</span>
            <p>{plate.caption}</p>
          </div>
        </>
      )}
    </ModalShell>
  );
}
