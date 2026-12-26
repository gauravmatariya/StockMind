import React from 'react';
import * as DialogPrimitive from '@radix-ui/react-dialog';
import { X } from 'lucide-react';
import { cn } from '../../lib/format';

export const Dialog = DialogPrimitive.Root;
export const DialogTrigger = DialogPrimitive.Trigger;
export const DialogClose = DialogPrimitive.Close;

export function DialogContent({
  children,
  title,
  description,
  variant = 'modal',
  className,
}: {
  children: React.ReactNode;
  title: string;
  description?: string;
  variant?: 'modal' | 'drawer';
  className?: string;
}) {
  return (
    <DialogPrimitive.Portal>
      <DialogPrimitive.Overlay className="fixed inset-0 z-50 bg-[#102A33]/40 backdrop-blur-[1px] animate-sm-overlay-in" />
      <DialogPrimitive.Content
        className={cn(
          'fixed z-50 bg-white border border-[#D5E0DD] shadow-xl focus:outline-none overflow-y-auto',
          variant === 'modal'
            ? 'left-1/2 top-1/2 -translate-x-1/2 -translate-y-1/2 w-[calc(100vw-2rem)] max-w-lg max-h-[88vh] rounded-xl p-5 sm:p-6 animate-sm-scale-in'
            : 'right-0 top-0 bottom-0 w-full max-w-xl border-l p-5 sm:p-6 animate-sm-drawer-in',
          className
        )}
      >
        <div className="flex items-start justify-between gap-4 pb-3 border-b border-[#EDF3F1]">
          <div>
            <DialogPrimitive.Title className="text-base font-semibold text-[#102A33]">
              {title}
            </DialogPrimitive.Title>
            {description && (
              <DialogPrimitive.Description className="text-xs text-[#415B63] mt-1">
                {description}
              </DialogPrimitive.Description>
            )}
          </div>
          <DialogPrimitive.Close
            aria-label="Close dialog"
            className="rounded-md p-1.5 text-[#415B63] hover:bg-[#EDF3F1] hover:text-[#102A33] cursor-pointer transition-colors"
          >
            <X className="h-4 w-4" />
          </DialogPrimitive.Close>
        </div>
        <div className="mt-4">{children}</div>
      </DialogPrimitive.Content>
    </DialogPrimitive.Portal>
  );
}
