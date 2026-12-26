import React from 'react';
import * as TabsPrimitive from '@radix-ui/react-tabs';
import { cn } from '../../lib/format';

export const Tabs = TabsPrimitive.Root;

export function TabsList({
  children,
  className,
}: {
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <TabsPrimitive.List
      className={cn(
        'inline-flex flex-wrap items-center gap-1 rounded-lg bg-[#EDF3F1] p-1 border border-[#D5E0DD]',
        className
      )}
    >
      {children}
    </TabsPrimitive.List>
  );
}

export function TabsTrigger({
  children,
  value,
  className,
}: {
  children: React.ReactNode;
  value: string;
  className?: string;
}) {
  return (
    <TabsPrimitive.Trigger
      value={value}
      className={cn(
        'px-3 py-1.5 text-xs sm:text-sm font-medium rounded-md transition-all duration-150 cursor-pointer text-[#415B63] hover:text-[#102A33] data-[state=active]:bg-white data-[state=active]:text-[#102A33] data-[state=active]:shadow-xs',
        className
      )}
    >
      {children}
    </TabsPrimitive.Trigger>
  );
}

export function TabsContent({
  children,
  value,
  className,
}: {
  children: React.ReactNode;
  value: string;
  className?: string;
}) {
  return (
    <TabsPrimitive.Content value={value} className={cn('animate-sm-fade-up', className)}>
      {children}
    </TabsPrimitive.Content>
  );
}
