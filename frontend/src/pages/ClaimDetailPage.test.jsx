import { screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { mockApi } from '../test/mockApi';
import { renderWithRouter } from '../test/render';
import ClaimDetailPage from './ClaimDetailPage';

const claim = {
  id: 'clm-1',
  claim_number: 'CLM-2026-00001',
  policy_number: 'POL-2026-00001',
  patient_name: 'Dana Whitfield',
  diagnosis: 'Knee arthroscopy',
  treatment_cost: 72000,
  hospital_name: 'Lakeside Medical Center',
  status: 'pending',
  risk_score: 0,
  risk_flags: [],
  extraction_confidence: 0.9,
};

const renderClaim = () => renderWithRouter(<ClaimDetailPage />, { route: '/claims/clm-1', path: '/claims/:id' });

describe('ClaimDetailPage', () => {
  it('runs validation and shows the risk result', async () => {
    let current = claim;
    const requests = mockApi({
      'GET /claims/clm-1': () => ({ data: current }),
      'POST /validate/clm-1': () => {
        current = { ...claim, status: 'flagged', risk_score: 72.5, risk_flags: ['Treatment cost exceeds $50,000'] };
        return {
          data: {
            claim_id: 'clm-1',
            risk_score: 72.5,
            risk_level: 'high',
            flags: [{ type: 'high_cost', description: 'Treatment cost exceeds $50,000', severity: 'medium' }],
            is_duplicate: false,
            ai_review: { ai_summary: 'Cost is high for an outpatient procedure.', status: 'mock', source: 'mock' },
          },
        };
      },
    });
    const { user } = renderClaim();

    // extraction_confidence is shown as completeness, not as a model confidence.
    expect(await screen.findByText('Completeness')).toBeInTheDocument();
    expect(screen.getByText('90%')).toBeInTheDocument();
    expect(screen.queryByText(/confidence/i)).not.toBeInTheDocument();

    await user.click(await screen.findByRole('button', { name: 'Validate' }));

    expect(await screen.findByText('Cost is high for an outpatient procedure.')).toBeInTheDocument();
    expect(screen.getByText('High risk, score 72.5')).toBeInTheDocument();
    expect(screen.getByText('Treatment cost exceeds $50,000')).toBeInTheDocument();
    expect(screen.getByText('medium')).toBeInTheDocument();
    expect(screen.getByText('Mock AI')).toBeInTheDocument();
    // The claim is reloaded so the stored score and status are shown.
    expect(await screen.findByText('Score: 72.5')).toBeInTheDocument();
    expect(requests.filter((request) => request.url === '/claims/clm-1')).toHaveLength(2);
  });

  it('keeps the current status when an update is rejected', async () => {
    mockApi({
      'GET /claims/clm-1': { data: claim },
      'PUT /claims/clm-1': { status: 401, data: { detail: 'Admin key required' } },
    });
    const { user } = renderClaim();

    await user.click(await screen.findByRole('button', { name: 'Approve' }));

    expect(await screen.findByRole('alert')).toHaveTextContent('Changing a claim status is disabled on the public demo.');
    expect(screen.getByText('pending')).toBeInTheDocument();
    expect(screen.queryByText('approved')).not.toBeInTheDocument();
  });

  it('traces each field to the line of the source document it came from', async () => {
    const sourceDoc = { id: 'doc-1', filename: 'invoice_dana.pdf', document_class: 'invoice', processing_status: 'processed' };
    mockApi({
      'GET /claims/clm-1': { data: { ...claim, document_ids: ['doc-1'] } },
      'GET /claims/clm-1/documents': { data: { documents: [sourceDoc] } },
      'GET /documents/doc-1': {
        data: { ...sourceDoc, extracted_text: 'Patient: Dana Whitfield\nPolicy: POL-2026-00001\nTotal due: $72,000.00' },
      },
    });
    const { user } = renderClaim();

    const patientLine = await screen.findByRole('button', { name: 'Show patient name in the document: Line 1' });
    expect(screen.getByRole('button', { name: 'Show treatment cost in the document: Line 3' })).toBeInTheDocument();
    // The claim's diagnosis, hospital and claim number are not in this invoice.
    expect(screen.getAllByText('Not in this document')).toHaveLength(3);
    expect(screen.getByText('3 of 6 values found in this document.')).toBeInTheDocument();

    await user.click(patientLine);

    expect(screen.getByText('Dana Whitfield', { selector: 'mark' })).toHaveAttribute('data-active', 'true');
  });

  it('opens the source document named in the link and switches between documents', async () => {
    const invoice = { id: 'doc-1', filename: 'invoice_dana.pdf', document_class: 'invoice', processing_status: 'processed' };
    const report = { id: 'doc-2', filename: 'report_dana.pdf', document_class: 'medical_report', processing_status: 'processed' };
    mockApi({
      'GET /claims/clm-1': { data: { ...claim, document_ids: ['doc-1', 'doc-2'] } },
      'GET /claims/clm-1/documents': { data: { documents: [invoice, report] } },
      'GET /documents/doc-1': { data: { ...invoice, extracted_text: 'Total due: $72,000.00' } },
      'GET /documents/doc-2': { data: { ...report, extracted_text: 'Diagnosis: Knee arthroscopy' } },
    });
    const { user } = renderWithRouter(<ClaimDetailPage />, { route: '/claims/clm-1?doc=doc-2', path: '/claims/:id' });

    expect(await screen.findByRole('region', { name: 'Text of report_dana.pdf' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Medical report' })).toHaveAttribute('aria-pressed', 'true');

    await user.click(screen.getByRole('button', { name: 'Invoice' }));

    expect(await screen.findByRole('region', { name: 'Text of invoice_dana.pdf' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Show treatment cost in the document: Line 1' })).toBeInTheDocument();
  });

  it("shows a reviewer's correction and that the stored risk score predates it", async () => {
    const invoice = { id: 'doc-1', filename: 'invoice_dana.pdf', document_class: 'invoice', processing_status: 'processed' };
    mockApi({
      'GET /claims/clm-1': {
        data: {
          ...claim,
          document_ids: ['doc-1'],
          policy_number: 'POL-2026-00002',
          risk_score_stale: true,
          corrections: {
            policy_number: {
              original_value: 'POL-2026-00001',
              previous_value: 'POL-2026-00001',
              corrected_at: '2026-11-28T09:15:00',
            },
          },
        },
      },
      'GET /claims/clm-1/documents': { data: { documents: [invoice] } },
      'GET /documents/doc-1': {
        data: { ...invoice, extracted_text: 'Patient: Dana Whitfield\nPolicy: POL-2026-00001\nTotal due: $72,000.00' },
      },
    });
    const { user } = renderClaim();

    const extracted = await screen.findByRole('button', { name: 'Show the extracted policy number in the document: Line 2' });
    const cell = extracted.closest('.field-cell');
    expect(within(cell).getByText('POL-2026-00002')).toBeInTheDocument();
    expect(within(cell).getByText('Corrected by a reviewer')).toBeInTheDocument();
    expect(within(cell).getByText('Extracted as POL-2026-00001')).toBeInTheDocument();
    expect(screen.getByText(/This score does not include the latest corrections yet/)).toBeInTheDocument();

    // The document still highlights where the extracted value was found.
    await user.click(extracted);
    expect(screen.getByText('POL-2026-00001', { selector: 'mark' })).toHaveAttribute('data-active', 'true');
  });

  describe('correcting a field', () => {
    const invoice = { id: 'doc-1', filename: 'invoice_dana.pdf', document_class: 'invoice', processing_status: 'processed' };
    const tracedClaim = { ...claim, document_ids: ['doc-1'] };
    const withInvoice = (routes) => ({
      'GET /claims/clm-1': { data: tracedClaim },
      'GET /claims/clm-1/documents': { data: { documents: [invoice] } },
      'GET /documents/doc-1': {
        data: { ...invoice, extracted_text: 'Patient: Dana Whitfield\nPolicy: POL-2026-00001\nTotal due: $72,000.00' },
      },
      ...routes,
    });
    const putRequests = (requests) => requests.filter((request) => request.method === 'PUT');

    it('saves a correction from the keyboard and labels it as a reviewer correction', async () => {
      const corrected = {
        ...tracedClaim,
        treatment_cost: 70500,
        risk_score_stale: true,
        corrections: {
          treatment_cost: { original_value: 72000, previous_value: 72000, corrected_at: '2026-11-28T09:15:00' },
        },
      };
      const requests = mockApi(withInvoice({ 'PUT /claims/clm-1': { data: corrected } }));
      const { user } = renderClaim();

      expect(await screen.findByRole('button', { name: 'Show treatment cost in the document: Line 3' })).toBeInTheDocument();
      screen.getByRole('button', { name: 'Edit treatment cost' }).focus();
      await user.keyboard('{Enter}');

      const input = screen.getByRole('textbox', { name: 'Treatment cost' });
      expect(input).toHaveValue('72000');
      expect(input).toHaveFocus();
      expect(input).toHaveAccessibleDescription(/An amount such as 1250\.00 or \$1,250\.00/);
      // The value opens selected, so typing replaces it.
      await user.keyboard('70500{Enter}');

      expect(await screen.findByText('Corrected by a reviewer')).toBeInTheDocument();
      expect(putRequests(requests).map((request) => request.body)).toEqual([{ treatment_cost: '70500' }]);
      expect(screen.getByText('$70,500')).toBeInTheDocument();
      // The field no longer points at a line for its value, but still shows where the extracted one was found.
      expect(screen.queryByRole('button', { name: 'Show treatment cost in the document: Line 3' })).not.toBeInTheDocument();
      expect(screen.getByText('Extracted as $72,000')).toBeInTheDocument();
      expect(screen.getByRole('button', { name: 'Show the extracted treatment cost in the document: Line 3' }))
        .toBeInTheDocument();
      expect(screen.getByText('2 of 6 values found in this document. 1 corrected by a reviewer.')).toBeInTheDocument();
      expect(screen.getByRole('button', { name: 'Edit treatment cost' })).toHaveFocus();
      expect(screen.getByText('Treatment cost saved as $70,500.')).toBeInTheDocument();
      // The stored score was calculated before the correction.
      expect(screen.getByText(/This score does not include the latest corrections yet/)).toBeInTheDocument();
    });

    it("shows the server's message next to the field and keeps the value typed", async () => {
      const message = 'Enter a date such as 2026-03-14, 03/14/2026 or Mar 14, 2026';
      mockApi(withInvoice({
        'PUT /claims/clm-1': {
          status: 422,
          data: { detail: [{ type: 'claim_date', loc: ['body', 'date_of_service'], msg: message, input: '15/01/2026' }] },
        },
      }));
      const { user } = renderClaim();

      await user.click(await screen.findByRole('button', { name: 'Edit service date' }));
      const input = screen.getByRole('textbox', { name: 'Service date' });
      expect(input).toHaveValue('');
      await user.type(input, '15/01/2026{Enter}');

      const error = await screen.findByRole('alert');
      expect(error).toHaveTextContent(message);
      expect(input.closest('.field-cell')).toContainElement(error);
      expect(input).toHaveAttribute('aria-invalid', 'true');
      expect(input).toHaveAccessibleDescription(new RegExp(`^${message}`));
      expect(input).toHaveValue('15/01/2026');
      expect(input).toHaveFocus();
      expect(screen.queryByText('Corrected by a reviewer')).not.toBeInTheDocument();
    });

    it('closes without saving on Escape, on Cancel or when nothing changed', async () => {
      const requests = mockApi(withInvoice());
      const { user } = renderClaim();

      await user.click(await screen.findByRole('button', { name: 'Edit patient name' }));
      expect(screen.getByRole('textbox', { name: 'Patient name' })).toHaveValue('Dana Whitfield');
      await user.keyboard('Someone else{Escape}');
      expect(screen.queryByRole('textbox', { name: 'Patient name' })).not.toBeInTheDocument();
      expect(screen.getByRole('button', { name: 'Edit patient name' })).toHaveFocus();
      expect(screen.getByRole('button', { name: 'Show patient name in the document: Line 1' })).toBeInTheDocument();

      await user.keyboard('{Enter}');
      await user.keyboard('{Enter}'); // saving the unchanged value
      expect(screen.queryByRole('textbox', { name: 'Patient name' })).not.toBeInTheDocument();

      await user.click(screen.getByRole('button', { name: 'Edit policy number' }));
      await user.click(screen.getByRole('button', { name: 'Cancel' }));
      expect(screen.queryByRole('textbox')).not.toBeInTheDocument();
      expect(putRequests(requests)).toHaveLength(0);
    });

    it('clears a field when its value is removed', async () => {
      const cleared = {
        ...claim,
        hospital_name: null,
        risk_score_stale: true,
        corrections: {
          hospital_name: {
            original_value: 'Lakeside Medical Center',
            previous_value: 'Lakeside Medical Center',
            corrected_at: '2026-11-28T09:15:00',
          },
        },
      };
      const requests = mockApi({ 'GET /claims/clm-1': { data: claim }, 'PUT /claims/clm-1': { data: cleared } });
      const { user } = renderClaim();

      await user.click(await screen.findByRole('button', { name: 'Edit hospital' }));
      await user.clear(screen.getByRole('textbox', { name: 'Hospital' }));
      await user.click(screen.getByRole('button', { name: 'Save' }));

      expect(await screen.findByText('Extracted as Lakeside Medical Center')).toBeInTheDocument();
      expect(putRequests(requests).map((request) => request.body)).toEqual([{ hospital_name: null }]);
      const cell = screen.getByText('Extracted as Lakeside Medical Center').closest('.field-cell');
      expect(within(cell).getByText('Missing')).toBeInTheDocument();
      expect(within(cell).getByText('Corrected by a reviewer')).toBeInTheDocument();
    });

    it('keeps other actions and fields locked while a correction is saved', async () => {
      let release;
      mockApi(withInvoice({
        'PUT /claims/clm-1': () => new Promise((resolve) => {
          release = () => resolve({ data: { ...tracedClaim, policy_number: 'POL-2026-00002' } });
        }),
      }));
      const { user } = renderClaim();

      await user.click(await screen.findByRole('button', { name: 'Edit policy number' }));
      await user.clear(screen.getByRole('textbox', { name: 'Policy number' }));
      await user.type(screen.getByRole('textbox', { name: 'Policy number' }), 'POL-2026-00002{Enter}');

      expect(await screen.findByRole('button', { name: 'Saving…' })).toBeDisabled();
      expect(screen.getByRole('button', { name: 'Approve' })).toBeDisabled();
      expect(screen.getByRole('button', { name: 'Validate' })).toBeDisabled();
      expect(screen.getByRole('button', { name: 'Edit patient name' })).toBeDisabled();

      release();
      expect(await screen.findByText('POL-2026-00002')).toBeInTheDocument();
      expect(screen.getByRole('button', { name: 'Approve' })).toBeEnabled();
    });
  });

  it('shows a not-found message instead of a sample claim', async () => {
    mockApi({ 'GET /claims/clm-1': { status: 404, data: { detail: 'Claim not found' } } });
    renderClaim();

    expect(await screen.findByText('Claim not found')).toBeInTheDocument();
    expect(screen.queryByText('James Williams')).not.toBeInTheDocument();
  });
});
