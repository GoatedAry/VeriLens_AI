import type { ComponentPropsWithoutRef } from 'react';

export function Card({ className = '', ...props }: ComponentPropsWithoutRef<'div'>) {
  return <div {...props} className={`vl-card ${className}`} />;
}

type PanelProps = ComponentPropsWithoutRef<'section'> & {
  glass?: boolean;
};

export function Panel({ glass, className = '', ...props }: PanelProps) {
  return <section {...props} className={`vl-panel ${className}`} data-glass={glass || undefined} />;
}
