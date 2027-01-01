import { screen } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';

import { PhoneSetupGuidePage } from './PhoneSetupGuidePage';

function serveApp(app: object | null) {
  server.use(http.get('/api/v1/away-from-home', () => HttpResponse.json({ app })));
}

describe('PhoneSetupGuidePage', () => {
  it('walks through the seven parts the setup kit names, the fix for a managed phone and the problems', () => {
    serveApp(null);
    renderPage(<PhoneSetupGuidePage />);

    expect(screen.getByRole('heading', { name: 'Phone setup guide' })).toBeInTheDocument();
    for (const part of [
      "1. Stop Family Link supervision (only if the child's account uses it)",
      '2. Remove every account from the phone',
      '3. Turn on USB debugging',
      '4. Run the setup kit on the computer',
      '5. Connect the phone to OptiGate',
      '6. Add the account back',
      '7. Finish',
      "Fixing a phone that's already set up",
      'Problems',
    ]) {
      expect(screen.getByRole('heading', { name: part })).toBeInTheDocument();
    }
    expect(screen.getByRole('link', { name: 'Back to Away from home' })).toHaveAttribute(
      'href',
      '/integrations/away-from-home',
    );
    expect(screen.getByRole('table', { name: 'Problems' })).toBeInTheDocument();
  });

  it('opens at the part the link named', () => {
    const shown: string[] = [];
    // jsdom has no scrolling.
    Element.prototype.scrollIntoView = function scrollIntoView(this: Element) {
      shown.push(this.id);
    };
    serveApp(null);
    renderPage(<PhoneSetupGuidePage />, { path: '/setup-a-phone#fix', pattern: '/setup-a-phone' });
    Reflect.deleteProperty(Element.prototype, 'scrollIntoView');

    expect(shown).toEqual(['fix']);
  });

  it('offers the kit once an app is uploaded, and never links to itself', async () => {
    serveApp({ version_code: 7, version_name: '0.1.7' });
    renderPage(<PhoneSetupGuidePage />);

    expect(await screen.findByRole('link', { name: 'Download setup kit' })).toHaveAttribute(
      'href',
      '/api/v1/away-from-home/app/setup-kit',
    );
    expect(screen.queryByRole('link', { name: 'Phone setup guide' })).toBeNull();
  });

  it('lists what another household needs first: Away from home and its own signed app', () => {
    serveApp(null);
    renderPage(<PhoneSetupGuidePage />);

    expect(
      screen.getByText(/Away from home turned on, with its public address and port set/),
    ).toBeInTheDocument();
    expect(screen.getByText(/signed with your household's own key/)).toBeInTheDocument();
  });

  it('says to upload the app first when there is none', async () => {
    serveApp(null);
    renderPage(<PhoneSetupGuidePage />);

    expect(
      await screen.findByText(/upload it on Integrations > Away from home first/),
    ).toBeInTheDocument();
  });
});
