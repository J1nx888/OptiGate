import '@fortawesome/fontawesome-svg-core/styles.css';
import './i18n';
// Installs the Axios CSRF / "signed out" hooks before the first request.
import './auth/authStore';

import { config as fontAwesomeConfig } from '@fortawesome/fontawesome-svg-core';
import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';

import { App } from './App';

// The stylesheet is imported above as a normal CSS file; don't let Font
// Awesome also inject a <style> tag at runtime.
fontAwesomeConfig.autoAddCss = false;

const container = document.getElementById('root');
if (!container) {
  throw new Error('index.html is missing the #root element');
}

createRoot(container).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
