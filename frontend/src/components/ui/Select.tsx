import React from 'react';
import * as SelectPrimitive from '@radix-ui/react-select';
import { Check, ChevronDown } from 'lucide-react';
import { cn } from '../../lib/format';

export interface SelectOption {
  value: string;
  label: string;
}

const ALL_SENTINEL = '__ALL__';

export function Select({
  value,
  onValueChange,
  options,
  placeholder = 'Select...',
  ariaLabel,
  disabled,
  className,
}: {
  value: string;
  onValueChange: (nextValue: string) => void;
  options: SelectOption[];
  placeholder?: string;
  ariaLabel?: string;
  disabled?: boolean;
  className?: string;
}) {
  const internalValue = value === '' ? ALL_SENTINEL : value;

  return (
    <SelectPrimitive.Root
      value={internalValue}
      onValueChange={(next) => onValueChange(next === ALL_SENTINEL ? '' : next)}
      disabled={disabled}
    >
      <SelectPrimitive.Trigger
        aria-label={ariaLabel}
        className={cn(
          'inline-flex h-9 items-center justify-between gap-2 rounded-lg border border-[#BACBC6] bg-white px-3 text-sm text-[#102A33] hover:bg-[#F5F8F7] disabled:opacity-60 disabled:cursor-not-allowed min-w-[140px] cursor-pointer',
          className
        )}
      >
        <SelectPrimitive.Value placeholder={placeholder} />
        <SelectPrimitive.Icon>
          <ChevronDown className="h-4 w-4 text-[#415B63] shrink-0" />
        </SelectPrimitive.Icon>
      </SelectPrimitive.Trigger>
      <SelectPrimitive.Portal>
        <SelectPrimitive.Content
          position="popper"
          sideOffset={4}
          className="z-50 max-h-64 min-w-[var(--radix-select-trigger-width)] overflow-hidden rounded-lg border border-[#D5E0DD] bg-white shadow-lg"
        >
          <SelectPrimitive.Viewport className="p-1">
            {options.map((opt) => {
              const itemVal = opt.value === '' ? ALL_SENTINEL : opt.value;
              return (
                <SelectPrimitive.Item
                  key={itemVal}
                  value={itemVal}
                  className="relative flex cursor-pointer select-none items-center rounded-md py-1.5 pl-7 pr-3 text-sm text-[#102A33] outline-none data-[highlighted]:bg-[#E6F4F2] data-[highlighted]:text-[#00554B]"
                >
                  <SelectPrimitive.ItemIndicator className="absolute left-2 inline-flex items-center">
                    <Check className="h-3.5 w-3.5 text-[#006C60]" />
                  </SelectPrimitive.ItemIndicator>
                  <SelectPrimitive.ItemText>{opt.label}</SelectPrimitive.ItemText>
                </SelectPrimitive.Item>
              );
            })}
          </SelectPrimitive.Viewport>
        </SelectPrimitive.Content>
      </SelectPrimitive.Portal>
    </SelectPrimitive.Root>
  );
}

export function Input({
  className,
  ...props
}: React.InputHTMLAttributes<HTMLInputElement>) {
  return (
    <input
      className={cn(
        'h-9 w-full rounded-lg border border-[#BACBC6] bg-white px-3 text-sm text-[#102A33] placeholder:text-[#5B747C] focus:border-[#006C60] focus:outline-none disabled:bg-[#EDF3F1] disabled:cursor-not-allowed',
        className
      )}
      {...props}
    />
  );
}

export function Label({
  className,
  children,
  ...props
}: React.LabelHTMLAttributes<HTMLLabelElement>) {
  return (
    <label className={cn('block text-xs font-medium text-[#25434D] mb-1', className)} {...props}>
      {children}
    </label>
  );
}
