/* Copyright 2017-present, The Visdom Authors */
import { useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { api } from '../context/AuthContext';

const VerifyEmail = () => {
  const [params] = useSearchParams();
  const token = params.get('token');
  const [state, setState] = useState(token ? 'loading' : 'error');
  const [message, setMessage] = useState(token ? 'Verifying your email address...' : 'This verification link is missing its token.');

  useEffect(() => {
    if (!token) return;
    api.post('/auth/verify-email', { token })
      .then(() => {
        setState('success');
        setMessage('Your email address is verified. You can now accept workspace invitations.');
      })
      .catch((error) => {
        setState('error');
        setMessage(error.response?.data?.detail || 'This verification link is invalid or expired.');
      });
  }, [params, token]);

  return (
    <main style={{ maxWidth: 520, margin: '80px auto', padding: 24, textAlign: 'center' }}>
      <h1>{state === 'success' ? 'Email verified' : state === 'error' ? 'Verification failed' : 'Verify email'}</h1>
      <p>{message}</p>
      <Link to="/">Go to Visdom</Link>
    </main>
  );
};

export default VerifyEmail;
