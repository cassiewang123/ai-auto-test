import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import CodeMirrorEditor from '../components/editor/CodeMirrorEditor';
import VariableUrlInput from '../components/editor/VariableUrlInput';

describe('CodeMirrorEditor & VariableUrlInput', () => {
  it('renders CodeMirror editor with JSON content and variable map', () => {
    const onChange = vi.fn();
    render(
      <CodeMirrorEditor
        value={'{"token": "{{epToken}}"}'}
        onChange={onChange}
        language="json"
        variableMap={{
          epToken: {
            value: 'abc-123',
            sourceLabel: '全局/工作区',
            referenceable: true,
          },
        }}
        data-testid="cm-test"
      />
    );

    expect(screen.getByTestId('cm-test')).toBeInTheDocument();
  });

  it('shows defined and undefined variable chips below URL input', () => {
    render(
      <VariableUrlInput
        value="{{baseUrl}}/users/{{missingVar}}"
        onChange={vi.fn()}
        variableNames={['baseUrl']}
        variableMap={{
          baseUrl: {
            value: 'http://api.local',
            sourceLabel: '环境',
            referenceable: true,
          },
        }}
        data-testid="url-input-test"
      />
    );

    expect(screen.getByTestId('url-input-test')).toBeInTheDocument();
    const definedChip = screen.getByText('{{baseUrl}}');
    const missingChip = screen.getByText('{{missingVar}}');
    expect(definedChip).toHaveClass('wb-cm-var-defined');
    expect(missingChip).toHaveClass('wb-cm-var-undefined');
  });
});
