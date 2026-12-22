import type { ComponentPropsWithoutRef } from 'react';

type BadgeProps = ComponentPropsWithoutRef<'span'> & {
  tone?: 'neutral' | 'info' | 'success' | 'warning' | 'danger';
};

export function Badge({ tone = 'neutral', className = '', ...props }: BadgeProps) {
  return <span {...props} className={`vl-badge ${className}`} data-tone={tone} />;
}
