/* Copyright 2017-present, The Visdom Authors */
import { useState } from 'react';
import { useLocation } from 'react-router-dom';
import { api } from '../context/AuthContext';
import AuthShell, { AuthLink, AuthLabel, AuthNote, AuthSubmit, AuthTextButton } from '../components/AuthShell';
import { useToast } from '../components/toast/useToast';
import { apiErrorText } from '../utils/authLinks';
import { supportHref } from '../utils/supportContact';
import usePageTitle from '../hooks/usePageTitle';

const MESSAGE = { fontSize: '13px', lineHeight: 1.5, color: 'var(--vis-text-muted)', margin: 0 };

const ForgotPassword = () => {
  usePageTitle('Forgot password');
  const location = useLocation();
  const toast = useToast();
  const [email, setEmail] = useState(location.state?.email || '');
  const [submitting, setSubmitting] = useState(false);
  const [outcome, setOutcome] = useState(null);

  const handleSubmit = async (e) => {
    e.preventDefault();
    setSubmitting(true);
    try {
      const { data } = await api.post('/auth/forgot-password', { email: email.trim() });
      setOutcome(data);
    } catch (err) {
      toast.error(apiErrorText(err, 'Could not send a reset link. Try again in a moment.'));
    } finally {
      setSubmitting(false);
    }
  };

  const backToSignIn = (
    <AuthNote>
      Remembered it?{' '}
      <AuthLink to="/login">Sign in</AuthLink>
    </AuthNote>
  );

  const help = supportHref(outcome?.support_contact, 'Password reset');
  const contact = help && <AuthLink href={help}>Contact support</AuthLink>;

  if (outcome && !outcome.email_enabled) {
    return (
      <AuthShell subtitle="Reset your password">
        <p style={MESSAGE} role="status">
          This server cannot send reset emails.
          {contact && <> {contact} for help getting back into your account.</>}
        </p>
        {backToSignIn}
      </AuthShell>
    );
  }

  if (outcome) {
    return (
      <AuthShell subtitle="Check your inbox">
        <p style={MESSAGE} role="status">
          If an account exists for <strong>{email.trim()}</strong>, look for a reset link in your inbox
          or spam folder. The link works once and expires in one hour.
        </p>
        <AuthNote>
          <span className="auth-actions">
            <AuthTextButton onClick={() => setOutcome(null)}>Request another link</AuthTextButton>
            {contact}
          </span>
        </AuthNote>
        {backToSignIn}
      </AuthShell>
    );
  }

  return (
    <AuthShell subtitle="Reset your password">
      <form onSubmit={handleSubmit} style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
        <p style={MESSAGE}>Enter your account email to request a one-time link to choose a new password.</p>
        <div>
          <AuthLabel htmlFor="forgot-email">Email Address</AuthLabel>
          <input
            id="forgot-email"
            type="email"
            required
            autoFocus
            className="visdom-input"
            placeholder="Your email address"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
          />
        </div>
        <AuthSubmit busy={submitting} busyText="Sending...">Send reset link</AuthSubmit>
      </form>
      {backToSignIn}
    </AuthShell>
  );
};

export default ForgotPassword;
