import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import { describe, expect, it } from 'vitest';

import { renderPage } from '@/test/renderWithProviders';

import { FileField } from './FileField';

/** A form that forgets the file once it is sent, as the import cards do. */
function Form() {
  const [file, setFile] = useState<File | null>(null);
  return (
    <>
      <FileField label="Choose list" accept=".csv" file={file} onChange={setFile} />
      <button
        onClick={() => {
          setFile(null);
        }}
      >
        Send
      </button>
    </>
  );
}

describe('FileField', () => {
  it('takes the same file again after it was sent', async () => {
    renderPage(<Form />);
    const list = new File(['a'], 'list.csv');

    await userEvent.upload(screen.getByLabelText('Choose list', { selector: 'input' }), list);
    expect(screen.getByText('list.csv')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Send' }));
    expect(screen.queryByText('list.csv')).toBeNull();

    await userEvent.upload(screen.getByLabelText('Choose list', { selector: 'input' }), list);
    expect(screen.getByText('list.csv')).toBeInTheDocument();
  });
});
