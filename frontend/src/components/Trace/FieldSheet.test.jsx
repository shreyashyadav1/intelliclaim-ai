import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { CLAIM_FIELDS, traceFields } from '../../utils/trace';
import FieldSheet from './FieldSheet';

const fields = CLAIM_FIELDS.map((field) => ({
  ...field,
  value: field.key === 'patient_name' ? 'Dana Whitfield' : null,
}));
const noop = () => {};
const correction = (originalValue) => ({
  original_value: originalValue,
  previous_value: originalValue,
  corrected_at: '2026-11-28T09:15:00',
});
const withField = (key, changes) => fields.map((field) => (field.key === key ? { ...field, ...changes } : field));

describe('FieldSheet', () => {
  it('says a value was corrected by a reviewer and where the extracted value was found', () => {
    const corrected = withField('treatment_cost', { value: 70500, correction: correction(72000) });
    // The claim page traces a corrected field by its extracted value.
    const traced = withField('treatment_cost', { value: 72000 });
    const trace = traceFields('Patient: Dana Whitfield\nTotal due: $72,000.00', traced);
    render(<FieldSheet fields={corrected} trace={trace} onActivate={noop} onLocate={noop} />);

    expect(screen.getByText('$70,500')).toBeInTheDocument();
    expect(screen.getByText('Corrected by a reviewer')).toBeInTheDocument();
    expect(screen.getByText('Extracted as $72,000')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Show the extracted treatment cost in the document: Line 2' }))
      .toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^Show treatment cost/ })).not.toBeInTheDocument();
    expect(screen.getByText('1 of 2 values found in this document. 1 corrected by a reviewer.')).toBeInTheDocument();
  });

  it('says when extraction found no value for a field a reviewer filled in', () => {
    const filled = withField('provider_id', { value: 'NPI-1234567890', correction: correction(null) });
    render(<FieldSheet fields={filled} onActivate={noop} onLocate={noop} />);

    expect(screen.getByText('Corrected by a reviewer')).toBeInTheDocument();
    expect(screen.getByText('Extraction found no value')).toBeInTheDocument();
    expect(screen.getByText('2 of 11 fields have a value. 1 corrected by a reviewer.')).toBeInTheDocument();
  });

  it('has no edit controls unless it is given an edit state', () => {
    const trace = traceFields('Patient: Dana Whitfield', fields);
    render(<FieldSheet fields={fields} trace={trace} onActivate={noop} onLocate={noop} />);

    expect(screen.getByRole('button', { name: 'Show patient name in the document: Line 1' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^Edit / })).not.toBeInTheDocument();
    expect(screen.queryByRole('status')).not.toBeInTheDocument();
  });

  it('offers an Edit button for every field when given an edit state', () => {
    const onStart = vi.fn();
    const edit = { key: null, saving: false, error: null, savedKey: null, disabled: false, onStart, onCancel: noop, onSave: noop };
    render(<FieldSheet fields={fields} onActivate={noop} onLocate={noop} edit={edit} />);

    expect(screen.getAllByRole('button', { name: /^Edit / })).toHaveLength(CLAIM_FIELDS.length);
    screen.getByRole('button', { name: 'Edit provider id' }).click();
    expect(onStart).toHaveBeenCalledWith('provider_id');
  });
});
