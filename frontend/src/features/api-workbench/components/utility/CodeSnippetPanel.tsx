import { useMemo, useState } from 'react';
import { Button, Empty, Select, Space, Switch, message } from 'antd';
import { CopyOutlined } from '@ant-design/icons';
import { copyTextToClipboard } from '../../../../utils/clipboard';
import type { Environment } from '../../../../types';
import type { RequestDraft, VariableMapEntry } from '../../store/types';
import { buildPreviewRequestFromDraft } from '../../utils/draftMapper';
import {
  CODE_SNIPPET_OPTIONS,
  generateCodeSnippet,
  type CodeSnippetLanguage,
} from '../../utils/codeGenerators';
import CodeMirrorEditor from '../editor/CodeMirrorEditor';

export interface CodeSnippetPanelProps {
  draft: RequestDraft | null;
  environment?: Environment | null;
  variableMap: Record<string, VariableMapEntry>;
}

export default function CodeSnippetPanel({
  draft,
  environment,
  variableMap,
}: CodeSnippetPanelProps) {
  const [language, setLanguage] = useState<CodeSnippetLanguage>('curl');
  const [resolveVars, setResolveVars] = useState(true);

  const snippet = useMemo(() => {
    if (!draft) return '';
    const preview = buildPreviewRequestFromDraft(
      draft,
      (name) =>
        resolveVars && variableMap[name]?.referenceable
          ? variableMap[name].value
          : undefined,
      resolveVars ? environment?.base_url : undefined
    );
    return generateCodeSnippet(language, preview);
  }, [draft, environment?.base_url, language, resolveVars, variableMap]);

  if (!draft) {
    return <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="打开一个请求即可生成代码片段" />;
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
        <Select
          size="small"
          value={language}
          onChange={setLanguage}
          options={CODE_SNIPPET_OPTIONS}
          style={{ flex: 1 }}
        />
        <Button
          size="small"
          type="primary"
          icon={<CopyOutlined />}
          onClick={async () => {
            await copyTextToClipboard(snippet);
            message.success('已复制代码片段');
          }}
        >
          复制
        </Button>
      </div>
      <Space size={6} style={{ fontSize: 12, color: '#64748b' }}>
        <Switch size="small" checked={resolveVars} onChange={setResolveVars} />
        <span>自动代入当前环境变量</span>
      </Space>
      <CodeMirrorEditor
        value={snippet}
        language={language.startsWith('python') ? 'python' : 'text'}
        readOnly
        minHeight="240px"
        maxHeight="520px"
      />
    </div>
  );
}
