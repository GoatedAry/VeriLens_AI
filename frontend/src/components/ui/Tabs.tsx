import { useId, type KeyboardEvent, type ReactNode } from 'react';

interface Tab<Value extends string> {
  value: Value;
  label: string;
  panel: ReactNode;
}

interface TabsProps<Value extends string> {
  label: string;
  tabs: readonly [Tab<Value>, ...Tab<Value>[]];
  value: Value;
  onChange: (value: Value) => void;
}

export function Tabs<Value extends string>({ label, tabs, value, onChange }: TabsProps<Value>) {
  const id = useId();
  const activeIndex = Math.max(0, tabs.findIndex((tab) => tab.value === value));

  function handleKeyDown(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    let target: number;
    switch (event.key) {
      case 'ArrowLeft':
        target = (index + tabs.length - 1) % tabs.length;
        break;
      case 'ArrowRight':
        target = (index + 1) % tabs.length;
        break;
      case 'Home':
        target = 0;
        break;
      case 'End':
        target = tabs.length - 1;
        break;
      default:
        return;
    }
    event.preventDefault();
    event.currentTarget.ownerDocument.getElementById(`${id}-tab-${target}`)?.focus();
    onChange(tabs[target].value);
  }

  return (
    <>
      <div className="vl-tablist" role="tablist" aria-label={label}>
        {tabs.map((tab, index) => (
          <button
            key={tab.value}
            className="vl-tab"
            type="button"
            role="tab"
            id={`${id}-tab-${index}`}
            aria-controls={`${id}-panel-${index}`}
            aria-selected={index === activeIndex}
            tabIndex={index === activeIndex ? 0 : -1}
            onClick={() => onChange(tab.value)}
            onKeyDown={(event) => handleKeyDown(event, index)}
          >
            {tab.label}
          </button>
        ))}
      </div>
      {tabs.map((tab, index) => (
        <div
          key={tab.value}
          className="vl-tab-panel"
          role="tabpanel"
          id={`${id}-panel-${index}`}
          aria-labelledby={`${id}-tab-${index}`}
          hidden={index !== activeIndex}
          tabIndex={0}
        >
          {index === activeIndex ? tab.panel : null}
        </div>
      ))}
    </>
  );
}
