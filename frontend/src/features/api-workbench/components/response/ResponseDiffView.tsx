import { useMemo } from 'react';
import { Empty, Space, Tag } from 'antd';
import { diffTextLines } from '../../../../utils/tools/textDiff';

export interface ResponseDiffViewProps {
  previousText: string;
  currentText: string;
}

export default function ResponseDiffView({
  previousText,
  currentText,
}: ResponseDiffViewProps) {
  const result = useMemo(
    () => diffTextLines(previousText, currentText),
    [previousText, currentText]
  );

  if (!previousText && !currentText) {
    return <Empty description="暂无可对比的响应文本" />;
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }} data-testid="wb-response-diff">
      <Space size={8}>
        <Tag color="green">新增 {result.added} 行</Tag>
        <Tag color="red">删除 {result.removed} 行</Tag>
        <Tag>未变 {result.unchanged} 行</Tag>
      </Space>
      <div className="wb-diff-view">
        {result.lines.map((line, index) => (
          <div
            key={index}
            className={`wb-diff-line${
              line.kind === 'added'
                ? ' is-added'
                : line.kind === 'removed'
                  ? ' is-removed'
                  : ''
            }`}
          >
            <span className="wb-diff-num">{line.leftNumber ?? ''}</span>
            <span className="wb-diff-num">{line.rightNumber ?? ''}</span>
            <span>{line.kind === 'added' ? '+' : line.kind === 'removed' ? '-' : ' '}</span>
            <span>{line.text || ' '}</span>
          </div>
        ))}
      </div>
    </div>
  );
}
