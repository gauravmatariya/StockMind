import React from 'react';
import { Loader2 } from 'lucide-react';
import { cn } from '../../lib/format';

export type ButtonVariant = 'primary' | 'secondary' | 'outline' | 'ghost' | 'danger';
export type ButtonSize = 'sm' | 'md' | 'lg';

interface ButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: ButtonSize;
  loading?: boolean;
}

const VARIANT_CLASSES: Record<ButtonVariant, string> = {
  primary:
    'bg-[#006C60] text-white hover:bg-[#00554B] border border-transparent shadow-xs disabled:bg-[#006C60]/50',
  secondary:
    'bg-[#102A33] text-white hover:bg-[#1A3E4B] border border-transparent shadow-xs disabled:bg-[#102A33]/50',
  outline:
    'bg-white text-[#102A33] border border-[#BACBC6] hover:bg-[#EDF3F1] hover:border-[#9EB4AE] disabled:bg-white/60 disabled:text-[#5B747C]',
  ghost:
    'bg-transparent text-[#25434D] border border-transparent hover:bg-[#EDF3F1] disabled:text-[#5B747C]',
  danger:
    'bg-[#B32635] text-white hover:bg-[#931E2B] border border-transparent shadow-xs disabled:bg-[#B32635]/50',
};

const SIZE_CLASSES: Record<ButtonSize, string> = {
  sm: 'h-8 px-3 text-xs rounded-md gap-1.5',
  md: 'h-9 px-4 text-sm rounded-lg gap-2',
  lg: 'h-11 px-5 text-sm rounded-lg gap-2',
};

export const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant = 'primary', size = 'md', loading, disabled, children, type = 'button', ...props }, ref) => {
    return (
      <button
        ref={ref}
        type={type}
        disabled={disabled || loading}
        className={cn(
          'inline-flex items-center justify-center font-medium transition-all duration-150 active:scale-[0.98] disabled:active:scale-100 cursor-pointer disabled:cursor-not-allowed whitespace-nowrap',
          VARIANT_CLASSES[variant],
          SIZE_CLASSES[size],
          className
        )}
        {...props}
      >
        {loading && <Loader2 className="h-4 w-4 animate-spin shrink-0" aria-hidden="true" />}
        {children}
      </button>
    );
  }
);
Button.displayName = 'Button';
