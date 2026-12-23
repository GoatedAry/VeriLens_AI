export function LoadingState({ label }: { label: string }) {
  return (
    <div className="vl-loading" role="status">
      <span className="vl-loading-indicator" aria-hidden="true" />
      {label}
    </div>
  );
}
