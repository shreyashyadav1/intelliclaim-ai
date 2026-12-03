import { Outlet, useLocation } from 'react-router-dom';
import Header from './Header';
import PageErrorBoundary from './PageErrorBoundary';
import ApiKeyPrompt from '../Shared/ApiKeyPrompt';
import DemoDataNote from '../Shared/DemoDataNote';
import OfflineBanner from '../Shared/OfflineBanner';
import './Layout.css';

export default function Layout() {
  const { pathname } = useLocation();
  return (
    <div className="layout-root">
      <a className="skip-link" href="#main-content">Skip to main content</a>
      <DemoDataNote />
      <Header />
      <OfflineBanner />
      <main className="layout-main" id="main-content" tabIndex={-1}>
        <PageErrorBoundary resetKey={pathname}>
          <Outlet />
        </PageErrorBoundary>
      </main>
      <ApiKeyPrompt />
    </div>
  );
}
