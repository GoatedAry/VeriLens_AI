import { fireEvent, render, screen } from '@testing-library/react';
import { useState } from 'react';
import { describe, expect, it, vi } from 'vitest';
import { Badge } from '../src/components/ui/Badge';
import { Button } from '../src/components/ui/Button';
import { Input } from '../src/components/ui/Input';
import { LoadingState } from '../src/components/ui/LoadingState';
import { Card, Panel } from '../src/components/ui/Surface';
import { Tabs } from '../src/components/ui/Tabs';

describe('shared design system', () => {
  it('preserves native form semantics and an explicitly requested submit type', () => {
    const onSubmit = vi.fn((event) => event.preventDefault());
    render(
      <form onSubmit={onSubmit}>
        <label htmlFor="case-input">Case title</label>
        <Input id="case-input" required aria-invalid="true" aria-describedby="case-error" />
        <span id="case-error">Enter a title</span>
        <Button variant="secondary">Preview</Button>
        <Button disabled>Archive</Button>
        <Button type="submit">Save</Button>
      </form>,
    );

    const input = screen.getByRole('textbox', { name: 'Case title' });
    expect(input).toBeRequired();
    expect(input).toBeInvalid();
    expect(input).toHaveAccessibleDescription('Enter a title');
    expect(screen.getByRole('button', { name: 'Archive' })).toBeDisabled();

    fireEvent.change(input, { target: { value: 'Case A' } });
    fireEvent.click(screen.getByRole('button', { name: 'Preview' }));
    expect(onSubmit).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(onSubmit).toHaveBeenCalledTimes(1);
  });

  it('exposes the surface name, status label, and text for a semantic badge', () => {
    render(
      <Panel aria-labelledby="case-heading" glass>
        <h2 id="case-heading">Investigation</h2>
        <Card><Badge tone="warning">Needs review</Badge></Card>
        <LoadingState label="Checking investigation…" />
      </Panel>,
    );

    expect(screen.getByRole('region', { name: 'Investigation' })).toBeVisible();
    expect(screen.getByText('Needs review')).toHaveAttribute('data-tone', 'warning');
    expect(screen.getByRole('status')).toHaveTextContent('Checking investigation…');
  });

  it('links tabs to panels and supports keyboard selection and wrapped focus', () => {
    function Example() {
      const [active, setActive] = useState<'claims' | 'evidence'>('claims');
      return (
        <Tabs
          label="Case sections"
          value={active}
          onChange={setActive}
          tabs={[
            { value: 'claims', label: 'Claims', panel: <p>Claims panel</p> },
            { value: 'evidence', label: 'Evidence', panel: <p>Evidence panel</p> },
          ]}
        />
      );
    }

    render(<Example />);
    expect(screen.getByRole('tablist', { name: 'Case sections' })).toBeVisible();
    const claims = screen.getByRole('tab', { name: 'Claims' });
    const evidence = screen.getByRole('tab', { name: 'Evidence' });
    const visiblePanel = () => screen.getByRole('tabpanel');

    claims.focus();
    expect(claims).toHaveAttribute('aria-controls', visiblePanel().id);
    expect(evidence).toHaveAttribute('tabindex', '-1');

    fireEvent.keyDown(claims, { key: 'ArrowLeft' });
    expect(evidence).toHaveFocus();
    expect(evidence).toHaveAttribute('aria-selected', 'true');
    expect(visiblePanel()).toHaveAccessibleName('Evidence');
    expect(screen.queryByText('Claims panel')).not.toBeInTheDocument();

    fireEvent.keyDown(evidence, { key: 'Home' });
    expect(claims).toHaveFocus();
    fireEvent.keyDown(claims, { key: 'End' });
    expect(evidence).toHaveFocus();
    fireEvent.keyDown(evidence, { key: 'ArrowRight' });
    expect(claims).toHaveFocus();
    expect(visiblePanel()).toHaveAccessibleName('Claims');

    fireEvent.click(evidence);
    expect(visiblePanel()).toHaveTextContent('Evidence panel');
  });
});
