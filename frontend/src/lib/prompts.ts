export interface DecisionPromptItem {
  id: string;
  prompt: string;
  subtitle: string;
  category: 'Risk' | 'Cash & Budget' | 'Supply Delay' | 'Forecast' | 'SKU Lookup';
  keywords: string[];
  getTargetPath: (prefix: string) => string;
}

export interface ScenarioPreset {
  id: string;
  label: string;
  shortHint: string;
  budgetMajor: string;
  delayDays: string;
  delayedSupplier: string;
  promoUplift: string;
  serviceTarget: string;
}

export const QUICK_SCENARIO_PRESETS: ScenarioPreset[] = [
  {
    id: 'tight-cash',
    label: 'Tight Cash ₹1.2L',
    shortHint: 'Cap weekly spend at ₹1,20,000 and defer lower-priority lines',
    budgetMajor: '120000',
    delayDays: '0',
    delayedSupplier: '',
    promoUplift: '0',
    serviceTarget: '0.95',
  },
  {
    id: 'nilgiri-delay',
    label: 'Nilgiri +4d Delay',
    shortHint: 'Add +4 days supplier transit delay on Nilgiri Tea Co.',
    budgetMajor: '250000',
    delayDays: '4',
    delayedSupplier: 'SUP-NILGIRI',
    promoUplift: '0',
    serviceTarget: '0.95',
  },
  {
    id: 'festive-spike',
    label: 'Festive +25% Spike',
    shortHint: '+25% promotional demand uplift at 98% service target',
    budgetMajor: '250000',
    delayDays: '0',
    delayedSupplier: '',
    promoUplift: '25',
    serviceTarget: '0.98',
  },
  {
    id: 'baseline',
    label: 'Reset Baseline',
    shortHint: 'Restore default ₹2,50,000 budget, zero delay, 95% target',
    budgetMajor: '250000',
    delayDays: '0',
    delayedSupplier: '',
    promoUplift: '0',
    serviceTarget: '0.95',
  },
];

export const DECISION_PROMPTS: DecisionPromptItem[] = [
  {
    id: 'stockout-before-delivery',
    prompt: 'Which SKUs will stock out before supplier delivery arrives?',
    subtitle: 'Filter inventory for expedite_or_transfer risk lines inside lead time',
    category: 'Risk',
    keywords: ['stockout', 'expedite', 'shortage', 'risk', 'transfer', 'urgent'],
    getTargetPath: (prefix) => `${prefix}/inventory?status=expedite_or_transfer`,
  },
  {
    id: 'tight-budget-120k',
    prompt: 'What happens if our weekly cash budget drops to ₹1,20,000?',
    subtitle: 'Run constrained MILP allocation at ₹1.2L and inspect deferred items',
    category: 'Cash & Budget',
    keywords: ['budget', 'cash', '120000', '1.2l', 'constrained', 'defer', 'rupee'],
    getTargetPath: (prefix) => `${prefix}/planner?budget=120000`,
  },
  {
    id: 'nilgiri-monsoon-delay',
    prompt: 'Simulate a 4-day monsoon delay on Nilgiri Tea Co.',
    subtitle: 'Stress-test lead time extension on SUP-NILGIRI under ₹2.5L budget',
    category: 'Supply Delay',
    keywords: ['delay', 'monsoon', 'nilgiri', 'lead time', 'sup-nilgiri', '4d'],
    getTargetPath: (prefix) => `${prefix}/planner?budget=250000&delay=4&supplier=SUP-NILGIRI`,
  },
  {
    id: 'festive-surge-25',
    prompt: 'Festive season +25% demand surge across warehouses',
    subtitle: 'Test promotional demand uplift (+25%) with 98% service level target',
    category: 'Cash & Budget',
    keywords: ['festive', 'promo', 'surge', 'uplift', '25%', '98%'],
    getTargetPath: (prefix) => `${prefix}/planner?promo=25&service=0.98`,
  },
  {
    id: 'missing-purchase-cost',
    prompt: 'Audit SKUs blocked because purchase cost is missing',
    subtitle: 'Find items flagged blocked_missing_cost before plan approval',
    category: 'Risk',
    keywords: ['cost', 'missing', 'blocked', 'approval', 'audit', 'unit_cost_minor'],
    getTargetPath: (prefix) => `${prefix}/inventory?status=blocked_missing_cost`,
  },
  {
    id: 'inspect-assam-tea',
    prompt: 'Inspect Assam Gold Tea (KM-TEA-250) 30-day ledger',
    subtitle: 'Open P10–P90 forecast chart, Explain Forecast drawer, and closing stock',
    category: 'SKU Lookup',
    keywords: ['km-tea-250', 'assam', 'tea', 'ledger', 'projection', 'p50'],
    getTargetPath: (prefix) => `${prefix || '/sample'}/inventory/KM-TEA-250`,
  },
  {
    id: 'compare-ets-backtest',
    prompt: 'Compare ETS vs baseline rolling backtest accuracy',
    subtitle: 'Review MAE, WAPE, signed bias, and simulated fill rate in Forecast Lab',
    category: 'Forecast',
    keywords: ['ets', 'backtest', 'mae', 'wape', 'bias', 'model', 'accuracy'],
    getTargetPath: (prefix) => `${prefix}/forecast-lab`,
  },
];
