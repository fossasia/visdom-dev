/* Copyright 2017-present, The Visdom Authors
 * SPDX-License-Identifier: Apache-2.0
 */
import { useEffect, useRef, useState } from 'react';
import { PanelLeftClose, PanelLeftOpen } from 'lucide-react';

// Shared with the staff console and kept separate from account data cleared at sign-out.
const PIN_KEY = 'visdom.ui.sidebar-pinned';

function readPin() {
  try {
    return localStorage.getItem(PIN_KEY) !== 'false';
  } catch {
    return true;
  }
}

export default function DashboardSidebar({ children }) {
  const sidebar = useRef(null);
  const [pinned, setPinned] = useState(readPin);
  const [dismissed, setDismissed] = useState(false);

  useEffect(() => {
    const sync = (event) => {
      if (event?.key && event.key !== PIN_KEY) return;
      setPinned(readPin());
      setDismissed(false);
    };
    window.addEventListener('storage', sync);
    window.addEventListener('pageshow', sync);
    // A different tab may have changed the preference since the first render.
    sync();
    return () => {
      window.removeEventListener('storage', sync);
      window.removeEventListener('pageshow', sync);
    };
  }, []);

  useEffect(() => {
    if (pinned) return;
    const side = sidebar.current;
    const dismiss = (event) => {
      if (event.key !== 'Escape' || event.defaultPrevented) return;
      if (side.matches(':hover') || side.contains(document.activeElement)) setDismissed(true);
    };
    window.addEventListener('keydown', dismiss);
    return () => window.removeEventListener('keydown', dismiss);
  }, [pinned]);

  function togglePin() {
    // Collapse even while the pointer is still over the toggle.
    setDismissed(pinned);
    setPinned(!pinned);
    try {
      localStorage.setItem(PIN_KEY, String(!pinned));
    } catch {
      // Keep the toggle usable when storage is blocked.
    }
  }

  const Icon = pinned ? PanelLeftClose : PanelLeftOpen;
  return (
    <aside
      ref={sidebar}
      className="gc-sidebar"
      aria-label="Dashboard navigation"
      data-pinned={pinned}
      data-dismissed={dismissed}
      onPointerEnter={() => setDismissed(false)}
      onFocus={() => setDismissed(false)}
    >
      <div className="gc-sidebar-heading">
        <button
          className="gc-sidebar-pin"
          type="button"
          aria-label="Pin sidebar"
          aria-pressed={pinned}
          title={pinned ? 'Unpin sidebar' : 'Pin sidebar'}
          onClick={togglePin}
        >
          <Icon size={18} aria-hidden="true" />
        </button>
        <a href="/" className="gc-logo" aria-label="Visdom home">
          <img src="/logo.svg" alt="" width="24" height="24" />
          <span>visdom</span>
        </a>
      </div>
      {children}
    </aside>
  );
}
