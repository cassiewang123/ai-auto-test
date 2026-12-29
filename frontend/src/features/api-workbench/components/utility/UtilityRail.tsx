import { Button, Tooltip } from 'antd';
import {
  CloseOutlined,
  CodeOutlined,
  FieldStringOutlined,
  RobotOutlined,
} from '@ant-design/icons';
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

const RAIL_ITEMS: Array<{
  key: Exclude<UtilityPanelKey, null>;
  label: string;
  shortLabel: string;
  icon: React.ReactNode;
}> = [
  { key: 'variables', label: '变量速查', shortLabel: '变量', icon: <FieldStringOutlined /> },
  { key: 'code', label: '代码生成', shortLabel: '代码', icon: <CodeOutlined /> },
  { key: 'ai', label: 'AI 助手', shortLabel: 'AI', icon: <RobotOutlined /> },
];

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
  const activeMeta = RAIL_ITEMS.find((item) => item.key === activePanel);

  return (
    <div className="wb-utility-container" data-testid="wb-utility-rail">
      {activePanel && activeMeta && (
        <div className="wb-utility-drawer" data-testid={`wb-utility-panel-${activePanel}`}>
          <div className="wb-utility-drawer-head">
            <span>{activeMeta.label}</span>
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
      )}

      <div className="wb-utility-rail">
        {RAIL_ITEMS.map((item) => (
          <Tooltip key={item.key} title={item.label} placement="left">
            <button
              type="button"
              className={`wb-utility-rail-btn${activePanel === item.key ? ' is-active' : ''}`}
              data-testid={`wb-rail-btn-${item.key}`}
              aria-label={item.label}
              onClick={() => onSelectPanel(item.key)}
            >
              {item.icon}
              <span className="wb-utility-rail-label">{item.shortLabel}</span>
            </button>
          </Tooltip>
        ))}
      </div>
    </div>
  );
}
