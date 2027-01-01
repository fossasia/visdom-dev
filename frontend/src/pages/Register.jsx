/* Copyright 2017-present, The Visdom Authors */
import { useEffect, useState } from 'react';
import { useNavigate, Link, useLocation } from 'react-router-dom';
import { Check, RefreshCw, X } from 'lucide-react';
import { useAuth, api } from '../context/AuthContext';
import PasswordInput from '../components/PasswordInput';
import { resolvePostAuthTarget, redirectAfterAuth } from '../utils/helpers';
import usePageTitle from '../hooks/usePageTitle';

const USERNAME_PATTERN = /^[A-Za-z0-9_-]{3,30}$/;

const Register = () => {
  usePageTitle('Create account');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [error, setError] = useState('');
  const [success, setSuccess] = useState('');
  const [submitting, setSubmitting] = useState(false);

  const [usernameMode, setUsernameMode] = useState('auto'); // 'auto' | 'custom'
  const [autoUsername, setAutoUsername] = useState('');
  const [autoUsernameLoading, setAutoUsernameLoading] = useState(true);
  const [customUsername, setCustomUsername] = useState('');
  const [usernameAvailable, setUsernameAvailable] = useState(null); // null | true | false
  const [checkedUsername, setCheckedUsername] = useState('');
  const [checkingUsername, setCheckingUsername] = useState(false);

  const { register, login } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const from = resolvePostAuthTarget(location);

  const fetchSuggestion = async (seed) => {
    setAutoUsernameLoading(true);
    try {
      const response = await api.get('/auth/generate-username', { params: seed ? { seed } : {} });
      setAutoUsername(response.data.username);
    } catch (err) {  
      console.error('Error generating username suggestion', err);
    } finally {
      setAutoUsernameLoading(false);
    }
  };

  useEffect(() => {
        // eslint-disable-next-line react-hooks/set-state-in-effect
fetchSuggestion();
  }, []);

  useEffect(() => {
    let isCurrent = true;

    if (usernameMode !== 'custom' || !customUsername) {
      // eslint-disable-next-line react-hooks/set-state-in-effect
      setUsernameAvailable(null);
      setCheckedUsername('');
      setCheckingUsername(false);
      return;
    }

    if (!USERNAME_PATTERN.test(customUsername)) {
      setUsernameAvailable(false);
      setCheckedUsername('');
      setCheckingUsername(false);
      return;
    }

    setCheckingUsername(true);
    const timeout = setTimeout(async () => {
      try {
        const response = await api.get('/auth/username-availability', { params: { username: customUsername } });
        if (isCurrent) {
          setUsernameAvailable(response.data.available);
          setCheckedUsername(customUsername);
        }
      } catch (err) { // eslint-disable-line no-unused-vars
        if (isCurrent) {
          setUsernameAvailable(null);
          setCheckedUsername('');
        }
      } finally {
        if (isCurrent) {
          setCheckingUsername(false);
        }
      }
    }, 400);

    return () => {
      isCurrent = false;
      clearTimeout(timeout);
    };
  }, [customUsername, usernameMode]);

  const handleEmailBlur = () => {
    if (usernameMode === 'auto' && email.includes('@')) {
      fetchSuggestion(email.split('@')[0]);
    }
  };

  const usernameIsValidCustom = usernameMode === 'custom'
    && USERNAME_PATTERN.test(customUsername)
    && !checkingUsername
    && checkedUsername === customUsername
    && usernameAvailable === true;
  const usernameReady = usernameMode === 'auto' ? Boolean(autoUsername) && !autoUsernameLoading : usernameIsValidCustom;

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError('');
    setSuccess('');

    if (password !== confirmPassword) {
      setError('Passwords do not match.');
      return;
    }

    if (!usernameReady) {
      setError('Please choose a valid, available username.');
      return;
    }

    const finalUsername = usernameMode === 'auto' ? autoUsername : customUsername;

    setSubmitting(true);
    try {
      await register(email, password, finalUsername);
      setSuccess('Account created! Logging you in...');
      await login(email, password);
      redirectAfterAuth(from, navigate);
    } catch (err) {  
      const detail = err.response?.data?.detail;
      let errorMsg = 'Registration failed. Please try again.';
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
      setSubmitting(false);
    }
  };

  return (
    <div className="auth-wrapper">
      <div className="visdom-panel auth-panel">
        <div style={{ textAlign: 'center', marginBottom: '24px' }}>
          <div className="visdom-logo" style={{ fontSize: '24px', margin: '0 0 4px 0', display: 'flex', alignItems: 'center', justifyContent: 'center', gap: '8px' }}>
            <Link to="/" style={{ display: 'flex', alignItems: 'center', gap: '8px', color: 'inherit', textDecoration: 'none' }}>
              <img src="/logo.svg" alt="Visdom Logo" style={{ height: '32px', width: '32px', borderRadius: 'var(--vis-radius-1)' }} />
              <span>visdom</span>
            </Link>
          </div>
          <h1 className="auth-title">Create your user account</h1>
        </div>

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

        {success && (
          <div style={{
            background: 'var(--vis-success-subtle)',
            border: '1px solid var(--vis-success-border)',
            borderRadius: 'var(--vis-radius-3)',
            padding: '10px',
            color: 'var(--vis-success-text)',
            fontSize: '13px',
            marginBottom: '16px'
          }}>
            {success}
          </div>
        )}

        <form onSubmit={handleSubmit} style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
          <div>
            <label htmlFor="register-email" style={{ display: 'block', fontSize: '13px', fontWeight: '600', color: 'var(--vis-text)', marginBottom: '6px' }}>
              Email Address
            </label>
            <input
              id="register-email"
              type="email"
              autoComplete="email"
              required
              className="visdom-input"
              placeholder="Your email address"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              onBlur={handleEmailBlur}
            />
          </div>

          <div>
            <label htmlFor="register-username" style={{ display: 'block', fontSize: '13px', fontWeight: '600', color: 'var(--vis-text)', marginBottom: '6px' }}>
              Username
            </label>

            <div style={{ display: 'flex', gap: '6px', marginBottom: '8px' }}>
              <button
                type="button"
                onClick={() => {
                  if (usernameMode === 'auto') return;
                  setUsernameMode('auto');
                  setUsernameAvailable(null);
                  setCheckedUsername('');
                }}
                className="visdom-btn"
                aria-pressed={usernameMode === 'auto'}
                style={{
                  flex: 1,
                  backgroundColor: usernameMode === 'auto' ? 'var(--vis-brand)' : undefined,
                  color: usernameMode === 'auto' ? 'var(--vis-text-on-accent)' : undefined,
                  borderColor: usernameMode === 'auto' ? 'var(--vis-brand-hover)' : undefined,
                }}
              >
                Auto-generate
              </button>
              <button
                type="button"
                onClick={() => {
                  if (usernameMode === 'custom') return;
                  setUsernameMode('custom');
                  setUsernameAvailable(null);
                  setCheckedUsername('');
                }}
                className="visdom-btn"
                aria-pressed={usernameMode === 'custom'}
                style={{
                  flex: 1,
                  backgroundColor: usernameMode === 'custom' ? 'var(--vis-brand)' : undefined,
                  color: usernameMode === 'custom' ? 'var(--vis-text-on-accent)' : undefined,
                  borderColor: usernameMode === 'custom' ? 'var(--vis-brand-hover)' : undefined,
                }}
              >
                Choose my own
              </button>
            </div>

            {usernameMode === 'auto' ? (
              <div style={{ display: 'flex', gap: '8px' }}>
                <output
                  id="register-username"
                  className="visdom-input"
                  style={{
                    flex: 1,
                    display: 'flex',
                    alignItems: 'center',
                    fontFamily: 'var(--vis-font-ui)',
                    color: 'var(--vis-text)',
                    background: 'var(--vis-bg-subtle)',
                  }}
                >
                  {autoUsernameLoading ? 'Generating...' : autoUsername}
                </output>
                <button
                  type="button"
                  onClick={() => fetchSuggestion(email.includes('@') ? email.split('@')[0] : undefined)}
                  className="visdom-btn"
                  title="Generate a different username"
                  style={{ width: '36px', padding: 0 }}
                >
                  <RefreshCw size={14} />
                </button>
              </div>
            ) : (
              <>
                <input
                  id="register-username"
                  type="text"
                  className="visdom-input"
                  placeholder="your_username"
                  value={customUsername}
                  onChange={(e) => {
                    setCustomUsername(e.target.value.trimStart());
                    setUsernameAvailable(null);
                    setCheckedUsername('');
                    setCheckingUsername(true);
                  }}
                  autoComplete="off"
                  spellCheck={false}
                />
                {customUsername && (
                  <div style={{ display: 'flex', alignItems: 'center', gap: '4px', marginTop: '6px', fontSize: '13px' }}>
                    {!USERNAME_PATTERN.test(customUsername) ? (
                      <span style={{ color: 'var(--vis-danger-text)' }}>
                        3-30 characters: letters, numbers, underscores, hyphens.
                      </span>
                    ) : checkingUsername ? (
                      <span style={{ color: 'var(--vis-text-muted)' }}>Checking availability...</span>
                    ) : usernameAvailable ? (
                      <span style={{ color: 'var(--vis-success-text)', display: 'flex', alignItems: 'center', gap: '4px' }}>
                        <Check size={12} /> Available
                      </span>
                    ) : (
                      <span style={{ color: 'var(--vis-danger-text)', display: 'flex', alignItems: 'center', gap: '4px' }}>
                        <X size={12} /> Already taken
                      </span>
                    )}
                  </div>
                )}
              </>
            )}
          </div>

          <div>
            <label htmlFor="register-password" style={{ display: 'block', fontSize: '13px', fontWeight: '600', color: 'var(--vis-text)', marginBottom: '6px' }}>
              Password
            </label>
            <PasswordInput
              required
              id="register-password"
              autoComplete="new-password"
              placeholder="Minimum 6 characters"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </div>

          <div>
            <label htmlFor="register-confirm-password" style={{ display: 'block', fontSize: '13px', fontWeight: '600', color: 'var(--vis-text)', marginBottom: '6px' }}>
              Confirm Password
            </label>
            <PasswordInput
              required
              id="register-confirm-password"
              autoComplete="new-password"
              placeholder="Re-enter password"
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.target.value)}
            />
          </div>

          <button type="submit" disabled={submitting || !usernameReady} className="visdom-btn">
            {submitting ? 'Creating account...' : 'Create Account'}
          </button>
        </form>

        <div style={{ textAlign: 'center', marginTop: '20px', fontSize: '13px', color: 'var(--vis-text-muted)' }}>
          Already have an account?{' '}
          <Link to={`/login${location.search}`} state={{ from: location.state?.from }} style={{ color: 'var(--vis-brand)', textDecoration: 'none', fontWeight: '600' }}>
            Sign in
          </Link>
        </div>

        <div style={{ textAlign: 'center', marginTop: '16px', fontSize: '13px', color: 'var(--vis-text-muted)' }}>
          <Link to={`/privacy${location.search}`} state={{ from: location.state?.from }}>Privacy</Link>
          {' · '}
          <Link to={`/cookies${location.search}`} state={{ from: location.state?.from }}>Cookies</Link>
        </div>
      </div>
    </div>
  );
};

export default Register;
