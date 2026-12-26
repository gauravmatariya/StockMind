import { useEffect, useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import * as DialogPrimitive from '@radix-ui/react-dialog';
import {
  ArrowRight,
  Command,
  Copy,
  Search,
  Sparkles,
  X,
} from 'lucide-react';
import { cn } from '../lib/format';
import { DECISION_PROMPTS, type DecisionPromptItem } from '../lib/prompts';
import { Badge } from './ui/Badge';
import { useToast } from './ui/Toast';

interface QuickNavTarget {
  id: string;
  label: string;
  subtitle: string;
  path: string;
  keywords: string[];
}

const CATEGORY_TONES: Record<
  DecisionPromptItem['category'],
  'red' | 'blue' | 'amber' | 'teal' | 'neutral'
> = {
  Risk: 'red',
  'Cash & Budget': 'blue',
  'Supply Delay': 'amber',
  Forecast: 'teal',
  'SKU Lookup': 'neutral',
};

export function CommandPromptModal({
  open,
  onOpenChange,
  isSampleMode = false,
}: {
  open: boolean;
  onOpenChange: (next: boolean) => void;
  isSampleMode?: boolean;
}) {
  const navigate = useNavigate();
  const { toast } = useToast();
  const [query, setQuery] = useState('');
  const [activeIndex, setActiveIndex] = useState(0);

  const prefix = isSampleMode ? '/sample' : '';

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      const isTyping =
        target &&
        (target.tagName === 'INPUT' ||
          target.tagName === 'TEXTAREA' ||
          target.tagName === 'SELECT' ||
          target.isContentEditable);

      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        onOpenChange(!open);
      } else if (!isTyping && e.key === '/' && !open) {
        e.preventDefault();
        onOpenChange(true);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [open, onOpenChange]);

  useEffect(() => {
    if (open) {
      setQuery('');
      setActiveIndex(0);
    }
  }, [open]);

  const navTargets: QuickNavTarget[] = useMemo(() => {
    const base: QuickNavTarget[] = [
      {
        id: 'nav-overview',
        label: 'Go to Inventory Overview',
        subtitle: 'KPIs, data readiness checklist, and needs-attention queue',
        path: `${prefix}/overview`,
        keywords: ['overview', 'kpi', 'home', 'dashboard'],
      },
      {
        id: 'nav-inventory',
        label: 'Go to Inventory Ledger',
        subtitle: 'Search SKUs, stock cover days, and inbound schedules',
        path: `${prefix}/inventory`,
        keywords: ['inventory', 'sku', 'stock', 'cover'],
      },
      {
        id: 'nav-planner',
        label: 'Go to Purchase Planner',
        subtitle: 'Budget-constrained MILP order optimization & approvals',
        path: `${prefix}/planner`,
        keywords: ['planner', 'budget', 'order', 'milp', 'purchase'],
      },
      {
        id: 'nav-forecast-lab',
        label: 'Go to Forecast Lab',
        subtitle: 'Rolling-origin accuracy, MAE, WAPE, and model comparison',
        path: `${prefix}/forecast-lab`,
        keywords: ['forecast', 'lab', 'backtest', 'wape', 'mae'],
      },
      {
        id: 'nav-suppliers',
        label: 'Go to Suppliers',
        subtitle: 'Lead-time variance, MOQs, pack sizes, and cost history',
        path: `${prefix}/suppliers`,
        keywords: ['supplier', 'lead time', 'moq', 'pack'],
      },
    ];

    if (!isSampleMode) {
      base.push(
        {
          id: 'nav-imports',
          label: 'Go to Imports & Sync',
          subtitle: 'CSV/XLSX templates, upload validation, and Shopify connector',
          path: '/imports',
          keywords: ['import', 'csv', 'xlsx', 'upload', 'shopify'],
        },
        {
          id: 'nav-alerts',
          label: 'Go to Operational Alerts',
          subtitle: 'Stockout risks, delayed POs, and stale snapshot alerts',
          path: '/alerts',
          keywords: ['alerts', 'exceptions', 'notifications'],
        },
        {
          id: 'nav-settings',
          label: 'Go to Workspace Settings',
          subtitle: 'Two-person review, roles, invites, and session revocation',
          path: '/settings',
          keywords: ['settings', 'members', 'invites', 'security', 'audit'],
        }
      );
    }
    return base;
  }, [prefix, isSampleMode]);

  const filteredPrompts = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return DECISION_PROMPTS;
    return DECISION_PROMPTS.filter(
      (item) =>
        item.prompt.toLowerCase().includes(q) ||
        item.subtitle.toLowerCase().includes(q) ||
        item.category.toLowerCase().includes(q) ||
        item.keywords.some((kw) => kw.includes(q))
    );
  }, [query]);

  const filteredNav = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return navTargets.slice(0, 4);
    return navTargets.filter(
      (item) =>
        item.label.toLowerCase().includes(q) ||
        item.subtitle.toLowerCase().includes(q) ||
        item.keywords.some((kw) => kw.includes(q))
    );
  }, [query, navTargets]);

  type CombinedItem =
    | { kind: 'prompt'; data: DecisionPromptItem }
    | { kind: 'nav'; data: QuickNavTarget };

  const combinedItems: CombinedItem[] = useMemo(
    () => [
      ...filteredPrompts.map((data) => ({ kind: 'prompt' as const, data })),
      ...filteredNav.map((data) => ({ kind: 'nav' as const, data })),
    ],
    [filteredPrompts, filteredNav]
  );

  useEffect(() => {
    setActiveIndex(0);
  }, [query]);

  const activateItem = (item: CombinedItem) => {
    onOpenChange(false);
    if (item.kind === 'prompt') {
      const target = item.data.getTargetPath(prefix);
      toast({
        title: 'Decision prompt applied',
        description: item.data.prompt,
        tone: 'teal',
      });
      navigate(target);
    } else {
      navigate(item.data.path);
    }
  };

  const handleCopyPrompt = (promptText: string) => {
    if (typeof navigator !== 'undefined' && navigator.clipboard) {
      void navigator.clipboard.writeText(promptText);
      toast({
        title: 'Prompt copied',
        description: promptText,
        tone: 'blue',
      });
    }
  };

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (combinedItems.length === 0) return;
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      setActiveIndex((i) => (i + 1) % combinedItems.length);
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      setActiveIndex((i) => (i - 1 + combinedItems.length) % combinedItems.length);
    } else if (e.key === 'Enter') {
      const current = combinedItems[activeIndex];
      if (current) {
        e.preventDefault();
        activateItem(current);
      }
    }
  };

  return (
    <DialogPrimitive.Root open={open} onOpenChange={onOpenChange}>
      <DialogPrimitive.Portal>
        <DialogPrimitive.Overlay className="fixed inset-0 z-50 bg-[#102A33]/45 backdrop-blur-[2px] animate-sm-overlay-in" />
        <DialogPrimitive.Content
          aria-label="Smart decision prompts and quick navigation"
          onKeyDown={handleKeyDown}
          className="fixed left-1/2 top-1/2 z-50 w-[calc(100vw-2rem)] max-w-2xl -translate-x-1/2 -translate-y-1/2 rounded-2xl border border-[#D5E0DD] bg-white shadow-2xl overflow-hidden animate-sm-scale-in focus:outline-none"
        >
          <DialogPrimitive.Title className="sr-only">
            Smart Decision Prompts
          </DialogPrimitive.Title>
          <DialogPrimitive.Description className="sr-only">
            Choose a curated inventory decision prompt or jump directly to a SKU or workspace view.
          </DialogPrimitive.Description>

          {/* Search Header */}
          <div className="flex items-center gap-2.5 border-b border-[#EDF3F1] px-4 py-3">
            <Sparkles className="h-4 w-4 text-[#006C60] shrink-0" aria-hidden="true" />
            <input
              type="text"
              autoFocus
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Ask a replenishment question, search an SKU (e.g. KM-TEA-250), or jump to a view..."
              className="flex-1 min-w-0 bg-transparent text-sm text-[#102A33] placeholder:text-[#5B747C] focus:outline-none"
            />
            <DialogPrimitive.Close
              aria-label="Close quick prompts"
              className="rounded-md p-1 text-[#415B63] hover:bg-[#EDF3F1] hover:text-[#102A33] cursor-pointer"
            >
              <X className="h-4 w-4" />
            </DialogPrimitive.Close>
          </div>

          {/* Results List */}
          <div className="max-h-[64vh] overflow-y-auto p-3 space-y-4">
            {combinedItems.length === 0 ? (
              <div className="py-8 text-center text-xs text-[#415B63]">
                <Search className="h-5 w-5 mx-auto mb-2 text-[#5B747C]" />
                No matching prompts or routes for &ldquo;{query}&rdquo;. Try &ldquo;stockout&rdquo;,
                &ldquo;budget&rdquo;, &ldquo;delay&rdquo;, or &ldquo;KM-TEA-250&rdquo;.
              </div>
            ) : (
              <>
                {filteredPrompts.length > 0 && (
                  <div className="space-y-1">
                    <div className="px-2 pb-1 text-[11px] font-semibold uppercase tracking-wider text-[#415B63]">
                      Smart Decision Prompts
                    </div>
                    {filteredPrompts.map((item, idx) => {
                      const isSelected = activeIndex === idx;
                      return (
                        <div
                          key={item.id}
                          className={cn(
                            'group flex items-center justify-between gap-2 rounded-xl px-3 py-2.5 transition-colors',
                            isSelected ? 'bg-[#E6F4F2]' : 'hover:bg-[#F5F8F7]'
                          )}
                        >
                          <button
                            type="button"
                            onMouseEnter={() => setActiveIndex(idx)}
                            onClick={() => activateItem({ kind: 'prompt', data: item })}
                            className="flex-1 min-w-0 text-left cursor-pointer"
                          >
                            <div className="flex flex-wrap items-center gap-2">
                              <Badge tone={CATEGORY_TONES[item.category]}>{item.category}</Badge>
                              <span className="text-sm font-medium text-[#102A33]">
                                {item.prompt}
                              </span>
                            </div>
                            <div className="text-xs text-[#415B63] mt-0.5 truncate">
                              {item.subtitle}
                            </div>
                          </button>

                          <div className="flex items-center gap-1 shrink-0">
                            <button
                              type="button"
                              aria-label={`Copy prompt: ${item.prompt}`}
                              title="Copy prompt"
                              onClick={(e) => {
                                e.stopPropagation();
                                handleCopyPrompt(item.prompt);
                              }}
                              className="rounded-md p-1.5 text-[#415B63] hover:bg-white hover:text-[#102A33] cursor-pointer"
                            >
                              <Copy className="h-3.5 w-3.5" />
                            </button>
                            <ArrowRight
                              className={cn(
                                'h-4 w-4 transition-transform',
                                isSelected
                                  ? 'text-[#006C60] translate-x-0.5'
                                  : 'text-[#5B747C]'
                              )}
                              aria-hidden="true"
                            />
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}

                {filteredNav.length > 0 && (
                  <div className="space-y-1">
                    <div className="px-2 pb-1 text-[11px] font-semibold uppercase tracking-wider text-[#415B63]">
                      Quick Navigation
                    </div>
                    {filteredNav.map((nav, navIdx) => {
                      const combinedIdx = filteredPrompts.length + navIdx;
                      const isSelected = activeIndex === combinedIdx;
                      return (
                        <button
                          key={nav.id}
                          type="button"
                          onMouseEnter={() => setActiveIndex(combinedIdx)}
                          onClick={() => activateItem({ kind: 'nav', data: nav })}
                          className={cn(
                            'w-full flex items-center justify-between gap-2 rounded-xl px-3 py-2 text-left transition-colors cursor-pointer',
                            isSelected ? 'bg-[#E6F4F2]' : 'hover:bg-[#F5F8F7]'
                          )}
                        >
                          <div className="min-w-0">
                            <div className="text-sm font-medium text-[#102A33]">{nav.label}</div>
                            <div className="text-xs text-[#415B63] truncate">{nav.subtitle}</div>
                          </div>
                          <ArrowRight className="h-4 w-4 text-[#5B747C] shrink-0" />
                        </button>
                      );
                    })}
                  </div>
                )}
              </>
            )}
          </div>

          {/* Footer Hints */}
          <div className="border-t border-[#EDF3F1] bg-[#FAFDFC] px-4 py-2.5 flex flex-wrap items-center justify-between gap-2 text-[11px] text-[#415B63]">
            <span className="inline-flex items-center gap-1.5">
              <Command className="h-3 w-3" />
              <span>Ctrl/Cmd + K or / to open · ↑↓ to navigate · Enter to run</span>
            </span>
            <span>{isSampleMode ? 'Running against Sample Indian Store' : 'Active workspace'}</span>
          </div>
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  );
}
