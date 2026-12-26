import React, { useEffect, useState } from 'react';
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router-dom';
import {
  AlertCircle,
  ArrowLeft,
  CheckCircle2,
  Clock,
  KeyRound,
  Mail,
  Store,
  UserCheck,
} from 'lucide-react';
import { useAuth } from '../contexts/AuthContext';
import { apiFetch, ApiClientError } from '../lib/api';
import { isSupabaseConfigured, supabase } from '../lib/supabase';
import { BrandLockup } from '../components/BrandMark';
import { Button } from '../components/ui/Button';
import { Card } from '../components/ui/Card';
import { Input, Label } from '../components/ui/Select';

type AuthView = 'signin' | 'signup' | 'forgot' | 'verify_sent';

function isRateLimitMessage(msg: string, status?: number): boolean {
  if (status === 429) return true;
  const lower = msg.toLowerCase();
  return lower.includes('rate limit') || lower.includes('429') || lower.includes('too many requests');
}

export function AuthPage() {
  const { session, refreshMe } = useAuth();
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const location = useLocation();

  const initialMode = searchParams.get('mode') === 'signup' ? 'signup' : 'signin';
  const nextPath = searchParams.get('next') || '/overview';
  const expiredReason = searchParams.get('reason') === 'session_expired';

  const [view, setView] = useState<AuthView>(initialMode);
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [fullName, setFullName] = useState('');
  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [infoMsg, setInfoMsg] = useState<string | null>(null);
  const [cooldownSec, setCooldownSec] = useState(0);

  // Check URL hash/query for expired auth link errors from Supabase email redirects
  useEffect(() => {
    const hashParams = new URLSearchParams(location.hash.replace(/^#/, ''));
    const errCode = hashParams.get('error_code') || searchParams.get('error_code');
    const errDesc = hashParams.get('error_description') || searchParams.get('error_description');
    if (errCode || errDesc) {
      setErrorMsg(
        errCode === 'otp_expired'
          ? 'This verification link has expired. Enter your email below to request a fresh link.'
          : errDesc || 'Authentication link is invalid or expired.'
      );
    }
  }, [location.hash, searchParams]);

  // Handle PKCE ?code= exchange if landed on /auth
  useEffect(() => {
    const code = searchParams.get('code');
    if (code && supabase) {
      supabase.auth.exchangeCodeForSession(code).then(({ error }) => {
        if (error) {
          setErrorMsg(error.message);
        } else {
          navigate(nextPath, { replace: true });
        }
      });
    }
  }, [searchParams, navigate, nextPath]);

  useEffect(() => {
    if (session && view !== 'verify_sent') {
      navigate(nextPath, { replace: true });
    }
  }, [session, view, navigate, nextPath]);

  useEffect(() => {
    if (cooldownSec <= 0) return;
    const timer = window.setInterval(() => {
      setCooldownSec((c) => (c > 0 ? c - 1 : 0));
    }, 1000);
    return () => window.clearInterval(timer);
  }, [cooldownSec]);

  const handleSignIn = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!supabase) return;
    setErrorMsg(null);
    setInfoMsg(null);
    setLoading(true);
    try {
      const { error } = await supabase.auth.signInWithPassword({
        email: email.trim(),
        password,
      });
      if (error) {
        if (error.message.toLowerCase().includes('email not confirmed')) {
          setView('verify_sent');
          setInfoMsg('Your email is not verified yet. Confirm the link in your inbox or resend below.');
        } else {
          setErrorMsg(error.message);
        }
        return;
      }
      await refreshMe();
      navigate(nextPath, { replace: true });
    } finally {
      setLoading(false);
    }
  };

  const handleSignUp = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!supabase) return;
    setErrorMsg(null);
    setInfoMsg(null);
    setLoading(true);
    try {
      const redirectTo = `${window.location.origin}/auth${
        nextPath !== '/overview' ? `?next=${encodeURIComponent(nextPath)}` : ''
      }`;
      const { data, error } = await supabase.auth.signUp({
        email: email.trim(),
        password,
        options: {
          data: { full_name: fullName.trim() },
          emailRedirectTo: redirectTo,
        },
      });
      if (error) {
        if (isRateLimitMessage(error.message, error.status)) {
          setCooldownSec(60);
          setErrorMsg(
            'Email sending rate limit reached (429). Wait 60 seconds before requesting another verification email.'
          );
        } else {
          setErrorMsg(error.message);
        }
        return;
      }
      if (data.session) {
        await refreshMe();
        navigate(nextPath, { replace: true });
      } else {
        setCooldownSec(60);
        setView('verify_sent');
      }
    } finally {
      setLoading(false);
    }
  };

  const handleResendVerification = async () => {
    if (!supabase || cooldownSec > 0 || !email.trim()) return;
    setErrorMsg(null);
    setInfoMsg(null);
    setLoading(true);
    try {
      const { error } = await supabase.auth.resend({
        type: 'signup',
        email: email.trim(),
        options: {
          emailRedirectTo: `${window.location.origin}/auth`,
        },
      });
      if (error) {
        if (isRateLimitMessage(error.message, error.status)) {
          setCooldownSec(60);
          setErrorMsg('Rate limit reached (429). Please wait 60 seconds before resending.');
        } else {
          setErrorMsg(error.message);
        }
        return;
      }
      setCooldownSec(60);
      setInfoMsg(`Verification link re-sent to ${email.trim()}.`);
    } finally {
      setLoading(false);
    }
  };

  const handleForgotPassword = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!supabase || cooldownSec > 0) return;
    setErrorMsg(null);
    setInfoMsg(null);
    setLoading(true);
    try {
      const { error } = await supabase.auth.resetPasswordForEmail(email.trim(), {
        redirectTo: `${window.location.origin}/auth/recovery`,
      });
      if (error) {
        if (isRateLimitMessage(error.message, error.status)) {
          setCooldownSec(60);
          setErrorMsg('Rate limit reached (429). Please wait 60 seconds before trying again.');
        } else {
          setErrorMsg(error.message);
        }
        return;
      }
      setCooldownSec(60);
      setInfoMsg(
        `If an account exists for ${email.trim()}, a password recovery link has been sent.`
      );
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen bg-[#F5F8F7] flex flex-col">
      <header className="border-b border-[#D5E0DD] bg-white px-4 sm:px-6 h-14 flex items-center justify-between">
        <Link to="/">
          <BrandLockup />
        </Link>
        <Link
          to="/sample/overview"
          className="inline-flex items-center gap-1.5 text-xs font-medium text-[#315AC3] hover:underline"
        >
          <Store className="h-3.5 w-3.5" />
          Explore Sample Store
        </Link>
      </header>

      <main className="flex-1 flex items-center justify-center px-4 py-8">
        <div className="w-full max-w-md space-y-4">
          {!isSupabaseConfigured && (
            <div
              role="alert"
              className="rounded-xl border border-[#F0D3A0] bg-[#FDF3E3] p-4 text-xs text-[#875000] space-y-1.5"
            >
              <div className="font-semibold">Supabase client environment not configured</div>
              <p>
                Set <code className="font-mono">VITE_SUPABASE_URL</code> and{' '}
                <code className="font-mono">VITE_SUPABASE_ANON_KEY</code> to enable account sign
                in. You can still explore the full{' '}
                <Link to="/sample/overview" className="underline font-medium">
                  Sample Store
                </Link>{' '}
                without credentials.
              </p>
            </div>
          )}

          {expiredReason && (
            <div
              role="alert"
              className="rounded-xl border border-[#F1BCC2] bg-[#FCECEF] p-3.5 text-xs text-[#B32635] flex items-center gap-2"
            >
              <AlertCircle className="h-4 w-4 shrink-0" />
              Your previous session expired or was revoked. Please sign in again.
            </div>
          )}

          <Card className="p-6">
            {view === 'verify_sent' ? (
              <div className="space-y-4">
                <div className="flex h-10 w-10 items-center justify-center rounded-full bg-[#E6F4F2] text-[#006C60]">
                  <Mail className="h-5 w-5" />
                </div>
                <div>
                  <h1 className="text-xl font-semibold text-[#102A33]">Check your inbox</h1>
                  <p className="mt-1 text-sm text-[#415B63]">
                    We sent a verification link to{' '}
                    <strong className="text-[#102A33]">{email}</strong>. Open the link in the same
                    browser to activate your account and create your workspace.
                  </p>
                </div>

                <div className="rounded-lg bg-[#F5F8F7] border border-[#D5E0DD] p-3 text-xs text-[#25434D] space-y-1">
                  <div className="font-semibold">Verification tips:</div>
                  <ul className="list-disc pl-4 space-y-1">
                    <li>Check spam or promotions folders if the email takes a minute.</li>
                    <li>Links expire after use; request a fresh link if expired.</li>
                    <li>Supabase enforces a 60-second cooldown between verification emails.</li>
                  </ul>
                </div>

                {errorMsg && (
                  <div
                    role="alert"
                    className="rounded-lg border border-[#F1BCC2] bg-[#FCECEF] p-3 text-xs text-[#B32635]"
                  >
                    {errorMsg}
                  </div>
                )}
                {infoMsg && (
                  <div
                    role="status"
                    className="rounded-lg border border-[#B2DDD6] bg-[#E6F4F2] p-3 text-xs text-[#00554B]"
                  >
                    {infoMsg}
                  </div>
                )}

                <div className="flex flex-col gap-2 pt-1">
                  <Button
                    variant="outline"
                    disabled={cooldownSec > 0 || !isSupabaseConfigured}
                    loading={loading}
                    onClick={handleResendVerification}
                  >
                    <Clock className="h-4 w-4" />
                    {cooldownSec > 0
                      ? `Resend available in ${cooldownSec}s`
                      : 'Resend verification email'}
                  </Button>
                  <Button
                    variant="ghost"
                    onClick={() => {
                      setView('signin');
                      setErrorMsg(null);
                      setInfoMsg(null);
                    }}
                  >
                    <ArrowLeft className="h-4 w-4" />
                    Back to sign in
                  </Button>
                </div>
              </div>
            ) : (
              <div className="space-y-5">
                <div>
                  <h1 className="text-xl font-semibold text-[#102A33]">
                    {view === 'signin'
                      ? 'Sign in to StockMind'
                      : view === 'signup'
                        ? 'Create your StockMind account'
                        : 'Reset your password'}
                  </h1>
                  <p className="mt-1 text-xs text-[#415B63]">
                    {view === 'signin'
                      ? 'Access your inventory workspace, forecasts, and purchase plans.'
                      : view === 'signup'
                        ? 'Start with email verification, then import CSV/XLSX or connect Shopify.'
                        : 'Enter your account email and we will send a password recovery link.'}
                  </p>
                </div>

                {errorMsg && (
                  <div
                    role="alert"
                    className="rounded-lg border border-[#F1BCC2] bg-[#FCECEF] p-3 text-xs text-[#B32635] flex items-start gap-2"
                  >
                    <AlertCircle className="h-4 w-4 shrink-0 mt-0.5" />
                    <span>{errorMsg}</span>
                  </div>
                )}

                {infoMsg && (
                  <div
                    role="status"
                    className="rounded-lg border border-[#B2DDD6] bg-[#E6F4F2] p-3 text-xs text-[#00554B] flex items-start gap-2"
                  >
                    <CheckCircle2 className="h-4 w-4 shrink-0 mt-0.5" />
                    <span>{infoMsg}</span>
                  </div>
                )}

                {view === 'forgot' ? (
                  <form onSubmit={handleForgotPassword} className="space-y-4">
                    <div>
                      <Label htmlFor="reset-email">Work email</Label>
                      <Input
                        id="reset-email"
                        type="email"
                        required
                        autoComplete="email"
                        placeholder="you@company.com"
                        value={email}
                        onChange={(e) => setEmail(e.target.value)}
                      />
                    </div>
                    <Button
                      type="submit"
                      className="w-full"
                      loading={loading}
                      disabled={cooldownSec > 0 || !isSupabaseConfigured}
                    >
                      {cooldownSec > 0
                        ? `Resend available in ${cooldownSec}s`
                        : 'Send recovery link'}
                    </Button>
                    <button
                      type="button"
                      onClick={() => {
                        setView('signin');
                        setErrorMsg(null);
                        setInfoMsg(null);
                      }}
                      className="w-full text-center text-xs font-medium text-[#415B63] hover:text-[#102A33] cursor-pointer"
                    >
                      Back to sign in
                    </button>
                  </form>
                ) : (
                  <form
                    onSubmit={view === 'signin' ? handleSignIn : handleSignUp}
                    className="space-y-4"
                  >
                    {view === 'signup' && (
                      <div>
                        <Label htmlFor="auth-name">Full name</Label>
                        <Input
                          id="auth-name"
                          type="text"
                          required
                          autoComplete="name"
                          placeholder="Aarav Shah"
                          value={fullName}
                          onChange={(e) => setFullName(e.target.value)}
                        />
                      </div>
                    )}

                    <div>
                      <Label htmlFor="auth-email">Email</Label>
                      <Input
                        id="auth-email"
                        type="email"
                        required
                        autoComplete="email"
                        placeholder="owner@company.com"
                        value={email}
                        onChange={(e) => setEmail(e.target.value)}
                      />
                    </div>

                    <div>
                      <div className="flex items-center justify-between">
                        <Label htmlFor="auth-password">Password</Label>
                        {view === 'signin' && (
                          <button
                            type="button"
                            onClick={() => {
                              setView('forgot');
                              setErrorMsg(null);
                              setInfoMsg(null);
                            }}
                            className="text-xs text-[#006C60] hover:underline mb-1 cursor-pointer"
                          >
                            Forgot password?
                          </button>
                        )}
                      </div>
                      <Input
                        id="auth-password"
                        type="password"
                        required
                        minLength={8}
                        autoComplete={view === 'signin' ? 'current-password' : 'new-password'}
                        placeholder="Minimum 8 characters"
                        value={password}
                        onChange={(e) => setPassword(e.target.value)}
                      />
                    </div>

                    <Button
                      type="submit"
                      className="w-full"
                      size="lg"
                      loading={loading}
                      disabled={!isSupabaseConfigured}
                    >
                      {view === 'signin' ? 'Sign in' : 'Create account'}
                    </Button>
                  </form>
                )}

                {view !== 'forgot' && (
                  <div className="pt-3 border-t border-[#EDF3F1] text-center text-xs text-[#415B63]">
                    {view === 'signin' ? (
                      <>
                        New to StockMind?{' '}
                        <button
                          type="button"
                          onClick={() => {
                            setView('signup');
                            setErrorMsg(null);
                            setInfoMsg(null);
                          }}
                          className="font-semibold text-[#006C60] hover:underline cursor-pointer"
                        >
                          Create an account
                        </button>
                      </>
                    ) : (
                      <>
                        Already have an account?{' '}
                        <button
                          type="button"
                          onClick={() => {
                            setView('signin');
                            setErrorMsg(null);
                            setInfoMsg(null);
                          }}
                          className="font-semibold text-[#006C60] hover:underline cursor-pointer"
                        >
                          Sign in
                        </button>
                      </>
                    )}
                  </div>
                )}
              </div>
            )}
          </Card>
        </div>
      </main>
    </div>
  );
}

export function RecoveryPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const [searchParams] = useSearchParams();

  const [ready, setReady] = useState(false);
  const [linkExpired, setLinkExpired] = useState(false);
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [saving, setSaving] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [done, setDone] = useState(false);

  useEffect(() => {
    const hashParams = new URLSearchParams(location.hash.replace(/^#/, ''));
    const errCode = hashParams.get('error_code') || searchParams.get('error_code');
    const errDesc = hashParams.get('error_description') || searchParams.get('error_description');
    if (errCode || errDesc) {
      setLinkExpired(true);
      setErrorMsg(
        errCode === 'otp_expired'
          ? 'This password recovery link has expired. Request a new recovery link from the sign-in page.'
          : errDesc || 'Recovery link is invalid or expired.'
      );
      setReady(true);
      return;
    }

    if (!supabase) {
      setReady(true);
      return;
    }

    const code = searchParams.get('code');
    if (code) {
      supabase.auth.exchangeCodeForSession(code).then(({ error }) => {
        if (error) {
          setLinkExpired(true);
          setErrorMsg(error.message);
        }
        setReady(true);
      });
      return;
    }

    const { data: listener } = supabase.auth.onAuthStateChange((event, nextSession) => {
      if (event === 'PASSWORD_RECOVERY' || nextSession) {
        setLinkExpired(false);
        setErrorMsg(null);
        setReady(true);
      }
    });

    supabase.auth.getSession().then(({ data }) => {
      if (!data.session && !location.hash.includes('access_token=')) {
        setLinkExpired(true);
        setErrorMsg('No active recovery session was found. Request a fresh password reset link.');
      }
      setReady(true);
    });

    return () => listener.subscription.unsubscribe();
  }, [location.hash, searchParams]);

  const handleUpdatePassword = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg(null);
    if (password.length < 8) {
      setErrorMsg('Password must be at least 8 characters.');
      return;
    }
    if (password !== confirmPassword) {
      setErrorMsg('Passwords do not match.');
      return;
    }
    if (!supabase) return;
    setSaving(true);
    try {
      const { error } = await supabase.auth.updateUser({ password });
      if (error) {
        setErrorMsg(error.message);
        return;
      }
      setDone(true);
      window.setTimeout(() => navigate('/overview', { replace: true }), 1200);
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="min-h-screen bg-[#F5F8F7] flex flex-col">
      <header className="border-b border-[#D5E0DD] bg-white px-4 sm:px-6 h-14 flex items-center justify-between">
        <Link to="/">
          <BrandLockup />
        </Link>
      </header>
      <main className="flex-1 flex items-center justify-center px-4 py-8">
        <Card className="w-full max-w-md p-6 space-y-4">
          <div className="flex h-10 w-10 items-center justify-center rounded-full bg-[#EBF0FA] text-[#315AC3]">
            <KeyRound className="h-5 w-5" />
          </div>
          <h1 className="text-xl font-semibold text-[#102A33]">Set a new password</h1>

          {!ready ? (
            <p className="text-sm text-[#415B63]">Validating recovery session…</p>
          ) : done ? (
            <div className="rounded-lg border border-[#B2DDD6] bg-[#E6F4F2] p-3 text-xs text-[#00554B] flex items-center gap-2">
              <CheckCircle2 className="h-4 w-4 shrink-0" />
              Password updated. Redirecting to your workspace…
            </div>
          ) : linkExpired ? (
            <div className="space-y-4">
              <div
                role="alert"
                className="rounded-lg border border-[#F1BCC2] bg-[#FCECEF] p-3 text-xs text-[#B32635]"
              >
                {errorMsg}
              </div>
              <Button className="w-full" onClick={() => navigate('/auth')}>
                Return to sign in &amp; request new link
              </Button>
            </div>
          ) : (
            <form onSubmit={handleUpdatePassword} className="space-y-4">
              {errorMsg && (
                <div
                  role="alert"
                  className="rounded-lg border border-[#F1BCC2] bg-[#FCECEF] p-3 text-xs text-[#B32635]"
                >
                  {errorMsg}
                </div>
              )}
              <div>
                <Label htmlFor="rec-pw">New password</Label>
                <Input
                  id="rec-pw"
                  type="password"
                  required
                  minLength={8}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                />
              </div>
              <div>
                <Label htmlFor="rec-pw-confirm">Confirm new password</Label>
                <Input
                  id="rec-pw-confirm"
                  type="password"
                  required
                  minLength={8}
                  value={confirmPassword}
                  onChange={(e) => setConfirmPassword(e.target.value)}
                />
              </div>
              <Button type="submit" className="w-full" loading={saving}>
                Update password
              </Button>
            </form>
          )}
        </Card>
      </main>
    </div>
  );
}

export function InvitePage() {
  const { session, refreshMe } = useAuth();
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const token = searchParams.get('token')?.trim() ?? '';

  const [accepting, setAccepting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const handleAccept = async () => {
    if (!token) return;
    setAccepting(true);
    setErrorMsg(null);
    try {
      await apiFetch('/api/v1/invites/accept', {
        method: 'POST',
        body: JSON.stringify({ token }),
      });
      await refreshMe();
      navigate('/overview', { replace: true });
    } catch (err) {
      if (err instanceof ApiClientError) {
        setErrorMsg(err.message);
      } else {
        setErrorMsg('Could not accept workspace invitation.');
      }
    } finally {
      setAccepting(false);
    }
  };

  return (
    <div className="min-h-screen bg-[#F5F8F7] flex flex-col">
      <header className="border-b border-[#D5E0DD] bg-white px-4 sm:px-6 h-14 flex items-center justify-between">
        <Link to="/">
          <BrandLockup />
        </Link>
      </header>
      <main className="flex-1 flex items-center justify-center px-4 py-8">
        <Card className="w-full max-w-md p-6 space-y-4">
          <div className="flex h-10 w-10 items-center justify-center rounded-full bg-[#E6F4F2] text-[#006C60]">
            <UserCheck className="h-5 w-5" />
          </div>
          <h1 className="text-xl font-semibold text-[#102A33]">Workspace invitation</h1>

          {!token ? (
            <div className="space-y-3">
              <p className="text-sm text-[#B32635]">
                No invitation token was found in this URL. Ask a workspace owner to generate a new
                single-use invite link.
              </p>
              <Button variant="outline" onClick={() => navigate('/')}>
                Go home
              </Button>
            </div>
          ) : !session ? (
            <div className="space-y-4">
              <p className="text-sm text-[#415B63]">
                Sign in or create an account with the invited email address to join this StockMind
                workspace.
              </p>
              <div className="flex flex-col gap-2">
                <Button
                  onClick={() =>
                    navigate(`/auth?next=${encodeURIComponent(`/invite?token=${token}`)}`)
                  }
                >
                  Sign in to accept invite
                </Button>
                <Button
                  variant="outline"
                  onClick={() =>
                    navigate(
                      `/auth?mode=signup&next=${encodeURIComponent(`/invite?token=${token}`)}`
                    )
                  }
                >
                  Create account to accept invite
                </Button>
              </div>
            </div>
          ) : (
            <div className="space-y-4">
              <p className="text-sm text-[#415B63]">
                You are signed in and ready to accept this single-use workspace invitation.
              </p>
              {errorMsg && (
                <div
                  role="alert"
                  className="rounded-lg border border-[#F1BCC2] bg-[#FCECEF] p-3 text-xs text-[#B32635]"
                >
                  {errorMsg}
                </div>
              )}
              <Button className="w-full" loading={accepting} onClick={handleAccept}>
                Accept invitation &amp; open workspace
              </Button>
            </div>
          )}
        </Card>
      </main>
    </div>
  );
}
