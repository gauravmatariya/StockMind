import React, { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ArrowRight, Building2, Store, Upload } from 'lucide-react';
import { useAuth } from '../contexts/AuthContext';
import { apiFetch, setStoredWorkspaceId } from '../lib/api';
import type { CreateWorkspacePayload, CreateWorkspaceResponse } from '../types/api';
import { BrandLockup } from './BrandMark';
import { Button } from './ui/Button';
import { Card } from './ui/Card';
import { ErrorBanner } from './ui/DataState';
import { Input, Label, Select } from './ui/Select';

export function WorkspaceWizard() {
  const { refreshMe, signOut, me } = useAuth();
  const navigate = useNavigate();

  const [name, setName] = useState('');
  const [currency, setCurrency] = useState('INR');
  const [timezone, setTimezone] = useState('Asia/Kolkata');
  const [reviewIntervalDays, setReviewIntervalDays] = useState('7');
  const [defaultUnit, setDefaultUnit] = useState('unit');
  const [firstLocationCode, setFirstLocationCode] = useState('BLR-WH1');
  const [firstLocationName, setFirstLocationName] = useState('Bengaluru Central');

  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<unknown>(null);

  const handleCurrencyChange = (nextCurrency: string) => {
    setCurrency(nextCurrency);
    if (nextCurrency === 'INR') setTimezone('Asia/Kolkata');
    if (nextCurrency === 'GBP') setTimezone('Europe/London');
    if (nextCurrency === 'USD') setTimezone('America/New_York');
  };

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      const payload: CreateWorkspacePayload = {
        name: name.trim(),
        currency,
        timezone,
        review_interval_days: Math.max(1, Number(reviewIntervalDays) || 7),
        default_unit: defaultUnit.trim() || 'unit',
        first_location_code: firstLocationCode.trim().toUpperCase(),
        first_location_name: firstLocationName.trim(),
      };
      const res = await apiFetch<CreateWorkspaceResponse>('/api/v1/workspaces', {
        method: 'POST',
        body: JSON.stringify(payload),
      });
      setStoredWorkspaceId(res.workspace.id);
      await refreshMe();
      navigate('/imports');
    } catch (err) {
      setError(err);
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="min-h-screen bg-[#F5F8F7] flex flex-col">
      <header className="border-b border-[#D5E0DD] bg-white px-4 sm:px-6 py-3 flex items-center justify-between">
        <BrandLockup />
        <div className="flex items-center gap-3 text-xs text-[#415B63]">
          <span className="hidden sm:inline">{me?.user.email}</span>
          <Button variant="ghost" size="sm" onClick={() => void signOut()}>
            Sign out
          </Button>
        </div>
      </header>

      <main className="flex-1 mx-auto w-full max-w-4xl px-4 py-8 sm:py-12">
        <div className="mb-6">
          <h1 className="text-2xl font-semibold text-[#102A33] tracking-tight">
            Set up your inventory workspace
          </h1>
          <p className="mt-1.5 text-sm text-[#415B63]">
            Choose your accounting currency, review cycle, and primary warehouse location — or
            explore the isolated Indian demo store immediately.
          </p>
        </div>

        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6 items-start">
          <Card className="lg:col-span-2 p-5 sm:p-6">
            <div className="flex items-center gap-2 text-sm font-semibold text-[#102A33] mb-4">
              <Building2 className="h-4 w-4 text-[#006C60]" />
              Primary path: Create workspace &amp; import your data
            </div>

            {Boolean(error) && (
              <div className="mb-4">
                <ErrorBanner error={error} title="Could not create workspace" />
              </div>
            )}

            <form onSubmit={handleCreate} className="space-y-4">
              <div>
                <Label htmlFor="ws-name">Business / organization name</Label>
                <Input
                  id="ws-name"
                  required
                  placeholder="e.g., Kaveri Retail Distributors"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                />
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <div>
                  <Label>Operating currency (no silent mixing)</Label>
                  <Select
                    ariaLabel="Operating currency"
                    value={currency}
                    onValueChange={handleCurrencyChange}
                    options={[
                      { value: 'INR', label: 'INR (₹) — Indian Rupee' },
                      { value: 'GBP', label: 'GBP (£) — British Pound' },
                      { value: 'USD', label: 'USD ($) — US Dollar' },
                    ]}
                  />
                </div>

                <div>
                  <Label>Business timezone</Label>
                  <Select
                    ariaLabel="Business timezone"
                    value={timezone}
                    onValueChange={setTimezone}
                    options={[
                      { value: 'Asia/Kolkata', label: 'Asia/Kolkata (IST)' },
                      { value: 'Europe/London', label: 'Europe/London (UK)' },
                      { value: 'America/New_York', label: 'America/New_York (ET)' },
                      { value: 'UTC', label: 'UTC' },
                    ]}
                  />
                </div>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <div>
                  <Label htmlFor="ws-review">Review interval (days)</Label>
                  <Input
                    id="ws-review"
                    type="number"
                    min={1}
                    max={90}
                    required
                    value={reviewIntervalDays}
                    onChange={(e) => setReviewIntervalDays(e.target.value)}
                  />
                </div>
                <div>
                  <Label htmlFor="ws-unit">Default base unit</Label>
                  <Input
                    id="ws-unit"
                    required
                    placeholder="unit, pack, kg, bottle"
                    value={defaultUnit}
                    onChange={(e) => setDefaultUnit(e.target.value)}
                  />
                </div>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <div>
                  <Label htmlFor="ws-loc-code">First warehouse / store code</Label>
                  <Input
                    id="ws-loc-code"
                    required
                    placeholder="BLR-WH1"
                    value={firstLocationCode}
                    onChange={(e) => setFirstLocationCode(e.target.value)}
                  />
                </div>
                <div>
                  <Label htmlFor="ws-loc-name">First location name</Label>
                  <Input
                    id="ws-loc-name"
                    required
                    placeholder="Bengaluru Central"
                    value={firstLocationName}
                    onChange={(e) => setFirstLocationName(e.target.value)}
                  />
                </div>
              </div>

              <div className="pt-2 flex flex-wrap items-center justify-between gap-3">
                <span className="text-xs text-[#415B63]">
                  Next step: upload CSV/XLSX templates or connect Shopify read-only sync.
                </span>
                <Button type="submit" loading={submitting} size="lg">
                  <Upload className="h-4 w-4" />
                  Create workspace &amp; import data
                </Button>
              </div>
            </form>
          </Card>

          <Card className="p-5 bg-[#FAFDFC]">
            <div className="flex items-center gap-2 text-sm font-semibold text-[#102A33]">
              <Store className="h-4 w-4 text-[#315AC3]" />
              Secondary path: Try Sample Store
            </div>
            <p className="mt-2 text-xs leading-relaxed text-[#415B63]">
              Want to inspect forecasts, P10–P90 bands, supplier delays, and MILP budget scenarios
              before uploading your own files? Explore our isolated Indian multi-warehouse sample
              store with zero effect on tenant tables.
            </p>
            <Button
              variant="outline"
              className="mt-4 w-full justify-between"
              onClick={() => navigate('/sample/overview')}
            >
              Explore sample store
              <ArrowRight className="h-4 w-4" />
            </Button>
          </Card>
        </div>
      </main>
    </div>
  );
}
