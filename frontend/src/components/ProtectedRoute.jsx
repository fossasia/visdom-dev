/* Copyright 2017-present, The Visdom Authors */
import { Navigate, useLocation } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';

export const ProtectedRoute = ({ children, signedOut }) => {
  const { user, loading } = useAuth();
  const location = useLocation();

  if (loading) {
    return (
      <div style={{
        display: 'flex',
        flexDirection: 'column',
        justifyContent: 'center',
        alignItems: 'center',
        height: '100vh',
        background: 'var(--vis-bg-canvas)',
        color: 'var(--vis-text)'
      }}>
        <div style={{
          width: '40px',
          height: '40px',
          border: '4px solid var(--vis-border-strong)',
          borderTopColor: 'var(--vis-accent)',
          borderRadius: 'var(--vis-radius-round)',
          animation: 'spin 1s linear infinite'
        }} />
        <p style={{ marginTop: '16px', fontSize: '14px', letterSpacing: '0.5px', color: 'var(--vis-text-muted)' }}>Checking Session...</p>
        <style>{`
          @keyframes spin {
            0% { transform: rotate(0deg); }
            100% { transform: rotate(360deg); }
          }
        `}</style>
      </div>
    );
  }

  if (!user && signedOut && !location.search) {
    return signedOut;
  }

  if (!user) {
    return <Navigate to="/login" state={{ from: location.pathname + location.search }} replace />;
  }

  return children;
};
