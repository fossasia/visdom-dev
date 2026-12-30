/* Copyright 2017-present, The Visdom Authors */
import { BrowserRouter, Routes, Route } from 'react-router-dom';
import { ProtectedRoute } from './components/ProtectedRoute';
import Login from './pages/Login';
import Register from './pages/Register';
import ForgotPassword from './pages/ForgotPassword';
import ResetPassword from './pages/ResetPassword';
import LegalPage from './pages/LegalPage';
import { COOKIES, PRIVACY } from './content/legal';
import Dashboard from './pages/Dashboard';
import JoinWorkspace from './pages/JoinWorkspace';
import Start from './pages/Start';
import NotFound from './pages/NotFound';

function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/login" element={<Login />} />
        <Route path="/register" element={<Register />} />
        <Route path="/forgot-password" element={<ForgotPassword />} />
        <Route path="/reset-password" element={<ResetPassword />} />
        <Route path="/privacy" element={<LegalPage title="Privacy" sections={PRIVACY} />} />
        <Route path="/cookies" element={<LegalPage title="Cookies" sections={COOKIES} />} />
        <Route
          path="/"
          element={
            <ProtectedRoute signedOut={<Start />}>
              <Dashboard />
            </ProtectedRoute>
          }
        />
        <Route
          path="/dashboard"
          element={
            <ProtectedRoute>
              <Dashboard />
            </ProtectedRoute>
          }
        />
        <Route
          path="/share/:linkId"
          element={
            <ProtectedRoute>
              <JoinWorkspace />
            </ProtectedRoute>
          }
        />
        <Route path="*" element={<NotFound />} />
      </Routes>
    </BrowserRouter>
  );
}

export default App;
