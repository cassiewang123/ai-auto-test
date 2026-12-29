import { useMemo } from 'react';
import { AutoComplete, Input, Tooltip } from 'antd';
import { buildVariableSuggestions } from '../../../../utils/variableSuggestions';
import type { VariableMapEntry } from '../../store/types';

export interface VariableUrlInputProps {
  value: string;
  onChange: (value: string) => void;
  variableNames: string[];
  variableMap: Record<string, VariableMapEntry>;
  envBaseUrl?: string;
  placeholder?: string;
  variant?: 'outlined' | 'borderless' | 'filled';
  onPressEnter?: () => void;
  'data-testid'?: string;
}

const TOKEN_SPLIT_RE = /(\{\{\s*[A-Za-z_][\w.-]*\s*\}\})/g;
const TOKEN_NAME_RE = /^\{\{\s*([A-Za-z_][\w.-]*)\s*\}\}$/;

export default function VariableUrlInput({
  value,
  onChange,
  variableNames,
  variableMap,
  envBaseUrl,
  placeholder = '输入请求 URL，如 /api/v1/users 或 {{baseUrl}}/users/:id',
  variant = 'outlined',
  onPressEnter,
  'data-testid': testId,
}: VariableUrlInputProps) {
  const options = useMemo(
    () => buildVariableSuggestions(value, variableNames),
    [value, variableNames]
  );

  const tokens = useMemo(() => {
    if (!value) return [];
    const found: Array<{ raw: string; name: string; entry?: VariableMapEntry }> = [];
    const regex = /\{\{\s*([A-Za-z_][\w.-]*)\s*\}\}/g;
    let m: RegExpExecArray | null;
    const seen = new Set<string>();
    while ((m = regex.exec(value)) !== null) {
      const name = m[1];
      if (seen.has(name)) continue;
      seen.add(name);
      found.push({ raw: m[0], name, entry: variableMap[name] });
    }
    return found;
  }, [value, variableMap]);

  const resolvedUrl = useMemo(() => {
    const trimmed = value.trim();
    if (!trimmed) return '';
    let rendered = trimmed.replace(TOKEN_SPLIT_RE, (segment) => {
      const match = TOKEN_NAME_RE.exec(segment);
      if (!match) return segment;
      const entry = variableMap[match[1]];
      return entry?.referenceable ? entry.value : segment;
    });
    if (!/^https?:\/\//i.test(rendered) && envBaseUrl) {
      rendered = `${envBaseUrl.replace(/\/+$/, '')}/${rendered.replace(/^\/+/, '')}`;
    }
    return rendered;
  }, [value, variableMap, envBaseUrl]);

  return (
    <div className="wb-url-input-wrap">
      <AutoComplete
        style={{ width: '100%' }}
        value={value}
        options={options}
        onChange={(next) => onChange(next)}
        onSelect={(next) => onChange(next)}
      >
        <Input
          variant={variant}
          placeholder={placeholder}
          onPressEnter={onPressEnter}
          data-testid={testId}
          style={{
            fontFamily: '"SF Mono", "JetBrains Mono", Menlo, Monaco, Consolas, monospace',
            fontSize: 12.5,
            background: variant === 'borderless' ? 'transparent' : undefined,
          }}
        />
      </AutoComplete>
      {tokens.length > 0 && (
        <div
          style={{
            display: 'flex',
            flexWrap: 'wrap',
            gap: 4,
            marginTop: 4,
          }}
        >
          {tokens.map((tok) => {
            const defined = Boolean(tok.entry && tok.entry.referenceable);
            const tip = defined
              ? `${tok.name} (${tok.entry?.sourceLabel}) = ${tok.entry?.value || '(空)'}${resolvedUrl ? `\n解析 URL: ${resolvedUrl}` : ''}`
              : `未定义变量：${tok.name}${tok.entry?.note ? `（${tok.entry.note}）` : ''}`;
            return (
              <Tooltip key={tok.name} title={<span style={{ whiteSpace: 'pre-wrap' }}>{tip}</span>}>
                <span
                  className={defined ? 'wb-cm-var-defined' : 'wb-cm-var-undefined'}
                  style={{ fontSize: 11, cursor: 'help' }}
                >
                  {`{{${tok.name}}}`}
                </span>
              </Tooltip>
            );
          })}
        </div>
      )}
    </div>
  );
}
