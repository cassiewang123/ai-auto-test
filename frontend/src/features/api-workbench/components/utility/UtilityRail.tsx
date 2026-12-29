import { Button } from 'antd';
import { CloseOutlined } from '@ant-design/icons';
import type { VariableEntry } from '../../../../components/quick-test/useQuickTestVariables';
import type { ExecutionResultData } from '../../../../services/api';
import type { Environment } from '../../../../types';
import type {
  AssertionDraftRow,
  RequestDraft,
  UtilityPanelKey,
  VariableMapEntry,
} from '../../store/types';
import AiAssistPanel from './AiAssistPanel';
import CodeSnippetPanel from './CodeSnippetPanel';
import VariableInspectorPanel from './VariableInspectorPanel';

export interface UtilityRailProps {
  activePanel: UtilityPanelKey;
  onSelectPanel: (key: UtilityPanelKey) => void;
  draft: RequestDraft | null;
  result: ExecutionResultData | null;
  environment?: Environment | null;
  variableEntries: VariableEntry[];
  variableMap: Record<string, VariableMapEntry>;
  variablesLoading: boolean;
  onReloadVariables: () => void;
  onAppendAssertions: (rows: AssertionDraftRow[]) => void;
}

const PANEL_LABELS: Record<Exclude<UtilityPanelKey, null>, string> = {
  variables: '变量速查',
  code: '代码生成',
  ai: 'AI 助手',
};

export default function UtilityRail({
  activePanel,
  onSelectPanel,
  draft,
  result,
  environment,
  variableEntries,
  variableMap,
  variablesLoading,
  onReloadVariables,
  onAppendAssertions,
}: UtilityRailProps) {
  if (!activePanel) return null;

  return (
    <div className="wb-utility-container" data-testid="wb-utility-rail">
      <div className="wb-utility-drawer" data-testid={`wb-utility-panel-${activePanel}`}>
        <div className="wb-utility-drawer-head">
          <span>{PANEL_LABELS[activePanel]}</span>
          <Button
            type="text"
            size="small"
            icon={<CloseOutlined />}
            onClick={() => onSelectPanel(activePanel)}
            aria-label="关闭工具面板"
          />
        </div>
        <div className="wb-utility-drawer-body">
          {activePanel === 'variables' && (
            <VariableInspectorPanel
              entries={variableEntries}
              extractedVariables={result?.extracted_variables}
              loading={variablesLoading}
              onReload={onReloadVariables}
            />
          )}
          {activePanel === 'code' && (
            <CodeSnippetPanel
              draft={draft}
              environment={environment}
              variableMap={variableMap}
            />
          )}
          {activePanel === 'ai' && (
            <AiAssistPanel
              draft={draft}
              result={result}
              onAppendAssertions={onAppendAssertions}
            />
          )}
        </div>
      </div>
    </div>
  );
}
