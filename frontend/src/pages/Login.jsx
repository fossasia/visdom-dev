/* Copyright 2017-present, The Visdom Authors */
import { useEffect, useRef, useState } from 'react';
import { useNavigate, Link, useLocation } from 'react-router-dom';
import { api, useAuth } from '../context/AuthContext';
import { useConfirm } from '../context/ConfirmContext';
import PasswordInput from '../components/PasswordInput';
import { useToast } from '../components/toast/useToast';
import { isAdminTarget, parseApiError, resolvePostAuthTarget, redirectAfterAuth } from '../utils/helpers';
import { formatMoment } from '../utils/billing';
import { invalidate } from '../utils/requestCache';
import usePageTitle from '../hooks/usePageTitle';

const Login = () => {
  usePageTitle('Sign in');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [submitting, setSubmitting] = useState(false);
  
  const { login, user, loading } = useAuth();
  const usedForm = useRef(false);
  const toast = useToast();
  const confirm = useConfirm();
  const navigate = useNavigate();
  const location = useLocation();
  const from = resolvePostAuthTarget(location, null);
  const wantsStaffConsole = from !== null && isAdminTarget(from);

  useEffect(() => {
    if (!loading && user?.has_staff_access && !usedForm.current && wantsStaffConsole) {
      redirectAfterAuth(from, navigate);
    }
  }, [from, wantsStaffConsole, loading, user, navigate]);

  const offerRenewal = async () => {
    let subscription;
    try {
      subscription = (await api.get('/billing/subscription')).data;
    } catch {
      return;
    }
    const { billing, plan } = subscription;
    if (!billing?.enabled || !billing.status || !billing.ends_at) return;
    const ok = await confirm({
      title: 'Keep your plan?',
      message: `Your ${plan.name} plan was set to end on ${formatMoment(billing.ends_at)}. Turn renewal back on?`,
      confirmText: 'Keep renewing',
      cancelText: 'Let it end',
    });
    if (!ok) return;
    try {
      const response = await api.post('/billing/renewal');
      invalidate('/billing/subscription');
      toast.success(`Your ${plan.name} plan renews on ${formatMoment(response.data.billing.renews_at)}.`);
    } catch (err) {
      toast.error(parseApiError(err, 'Could not turn renewal back on. Try it from Manage billing.'));
    }
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (loading || submitting) return;
    setError('');
    usedForm.current = true;
    setSubmitting(true);
    
    try {
      const signedIn = await login(email, password);
      if (signedIn?.deletion_cancelled) {
        toast.success('Welcome back. Your account is no longer set to be deleted.', { duration: 8000 });
        await offerRenewal();
      }
      const home = signedIn?.has_staff_access ? '/admin/' : '/';
      redirectAfterAuth(from ?? home, navigate);
    } catch (err) {
      const detail = err.response?.data?.detail;
      let errorMsg = 'Login failed. Please check your credentials.';
      if (typeof detail === 'string') {
        errorMsg = detail;
      } else if (Array.isArray(detail)) {
        errorMsg = detail.map(d => {
          if (d.msg === 'String should have at least 6 characters') {
            return 'Password should have atleast 6 characters';
          }
          return d.msg;
        }).join(', ');
      }
      setError(errorMsg);
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <main className="auth-wrapper" aria-label="Sign in">
      <div className="visdom-panel auth-panel">
        <div style={{ textAlign: 'center', marginBottom: '24px' }}>
          <h2 className="visdom-logo" style={{ fontSize: '24px', margin: '0 0 4px 0', display: 'flex', alignItems: 'center', justifyContent: 'center', gap: '8px' }}>
            <Link to="/" style={{ display: 'flex', alignItems: 'center', gap: '8px', color: 'inherit', textDecoration: 'none' }}>
              <img src="/logo.svg" alt="Visdom Logo" style={{ height: '32px', width: '32px', borderRadius: 'var(--vis-radius-1)' }} />
              <span>visdom</span>
            </Link>
          </h2>
          <div style={{ color: 'var(--vis-text-muted)', fontSize: '13px' }}>{wantsStaffConsole ? 'Sign in to the staff console' : 'Sign in to manage your workspaces'}</div>
        </div>

        {!loading && user && !user.has_staff_access && wantsStaffConsole && (
          <div role="status" style={{ color: 'var(--vis-text-muted)', fontSize: '13px', marginBottom: '16px', textAlign: 'center' }}>
            You are signed in as {user.email}, which has no staff access. Sign in with a staff account to continue.
          </div>
        )}

        {error && (
          <div style={{
            background: 'var(--vis-danger-subtle)',
            border: '1px solid var(--vis-danger-border)',
            borderRadius: 'var(--vis-radius-3)',
            padding: '10px',
            color: 'var(--vis-danger-text)',
            fontSize: '13px',
            marginBottom: '16px'
          }}>
            {error}
          </div>
        )}

        <form onSubmit={handleSubmit} style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
          <div>
            <label htmlFor="login-email" style={{ display: 'block', fontSize: '13px', fontWeight: '600', color: 'var(--vis-text-muted)', marginBottom: '6px' }}>
              Email Address
            </label>
            <input
              id="login-email"
              type="email"
              autoComplete="email"
              required
              className="visdom-input"
              placeholder="Your email address"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
          </div>

          <div>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', marginBottom: '6px' }}>
              <label htmlFor="login-password" style={{ fontSize: '13px', fontWeight: '600', color: 'var(--vis-text-muted)' }}>
                Password
              </label>
              <Link to="/forgot-password" state={{ email }} style={{ fontSize: '13px', color: 'var(--vis-brand)', textDecoration: 'none' }}>
                Forgot password?
              </Link>
            </div>
            <PasswordInput
              id="login-password"
              required
              autoComplete="current-password"
              placeholder="••••••••"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </div>

          <button type="submit" disabled={loading || submitting} className="visdom-btn" style={{
            width: '100%',
            height: '32px',
            backgroundColor: 'var(--vis-brand)',
            color: 'var(--vis-text-on-accent)',
            borderColor: 'var(--vis-brand-hover)',
            marginTop: '6px'
          }}>
            {loading ? 'Checking session...' : submitting ? 'Signing in...' : 'Sign In'}
          </button>
        </form>

        <div style={{ textAlign: 'center', marginTop: '20px', fontSize: '13px', color: 'var(--vis-text-muted)' }}>
          Don't have an account?{' '}
          <Link to={`/register${location.search}`} state={{ from: location.state?.from }} style={{ color: 'var(--vis-brand)', textDecoration: 'none', fontWeight: '600' }}>
            Sign up
          </Link>
        </div>

        <div style={{ textAlign: 'center', marginTop: '16px', fontSize: '13px', color: 'var(--vis-text-muted)' }}>
          <Link to={`/privacy${location.search}`} state={{ from: location.state?.from }} style={{ color: 'var(--vis-text-muted)' }}>Privacy</Link>
          {' · '}
          <Link to={`/cookies${location.search}`} state={{ from: location.state?.from }} style={{ color: 'var(--vis-text-muted)' }}>Cookies</Link>
        </div>
      </div>
    </main>
  );
};

export default Login;
