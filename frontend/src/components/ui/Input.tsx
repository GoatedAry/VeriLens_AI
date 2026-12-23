import type { ComponentPropsWithRef } from 'react';

export function Input({ className = '', ...props }: ComponentPropsWithRef<'input'>) {
  return <input {...props} className={`vl-input ${className}`} />;
}
