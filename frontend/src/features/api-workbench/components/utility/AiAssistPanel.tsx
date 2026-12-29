import { useState } from 'react';
import { Alert, Button, Card, Empty, Space, Tag, message } from 'antd';
import { BulbOutlined, BugOutlined, PlusOutlined } from '@ant-design/icons';
import { aiApi, type ExecutionResultData } from '../../../../services/api';
import type { AssertionDraftRow, RequestDraft } from '../../store/types';
import { createAssertionDraftRow } from '../../utils/draftMapper';

export interface AiAssistPanelProps {
  draft: RequestDraft | null;
  result: ExecutionResultData | null;
  onAppendAssertions: (rows: AssertionDraftRow[]) => void;
}

export default function AiAssistPanel({
  draft,
  result,
  onAppendAssertions,
}: AiAssistPanelProps) {
  const [loadingAssert, setLoadingAssert] = useState(false);
  const [loadingAnalyze, setLoadingAnalyze] = useState(false);
  const [suggested, setSuggested] = useState<any[]>([]);
  const [diagnosis, setDiagnosis] = useState<string | null>(null);

  if (!draft) {
    return <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="请先打开一个请求 Tab" />;
  }

  async function handleRecommendAssertions() {
    if (!result?.response) {
      message.info('请先发送一次请求以获取响应样本');
      return;
    }
    const raw = result.response.body ?? result.response.text;
    let sample: Record<string, any> | null = null;
    if (raw && typeof raw === 'object' && !Array.isArray(raw)) {
      sample = raw as Record<string, any>;
    } else if (Array.isArray(raw)) {
      sample = { items: raw };
    } else if (typeof raw === 'string' && raw.trim()) {
      try {
        const parsed = JSON.parse(raw);
        if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
          sample = parsed as Record<string, any>;
        } else if (Array.isArray(parsed)) {
          sample = { items: parsed };
        }
      } catch {
        sample = null;
      }
    }
    if (!sample) {
      message.warning('当前响应不是 JSON 结构，暂无法基于响应推荐断言');
      return;
    }
    setLoadingAssert(true);
    try {
      const res = await aiApi.recommendAssertions({
        response_sample: sample,
      });
      const list = Array.isArray(res.data?.assertions) ? res.data.assertions : [];
      setSuggested(list);
      if (list.length === 0) message.info('AI 未生成新的断言建议');
    } catch (err: any) {
      message.error(err?.message || 'AI 推荐断言失败');
    } finally {
      setLoadingAssert(false);
    }
  }

  async function handleAnalyzeFailure() {
    if (!result) {
      message.info('请先执行一次请求');
      return;
    }
    setLoadingAnalyze(true);
    try {
      const payload = {
        test_case_id: result.test_case_id || 'adhoc',
        status: result.status || 'failed',
        duration: typeof result.duration === 'number' ? result.duration : 0,
        request:
          result.request ??
          (draft
            ? { method: draft.method, url: draft.url, headers: {}, params: {} }
            : undefined),
        response: result.response ?? undefined,
        assertion_results: result.assertion_results ?? [],
        extracted_variables: result.extracted_variables ?? [],
        error_message: result.error_message ?? null,
        executed_at: result.executed_at || new Date().toISOString(),
      };
      const res = await aiApi.analyzeFailure(payload);
      const text =
        typeof res.data === 'string'
          ? res.data
          : res.data?.analysis || res.data?.summary || JSON.stringify(res.data, null, 2);
      setDiagnosis(text);
    } catch (err: any) {
      message.error(err?.message || 'AI 诊断失败');
    } finally {
      setLoadingAnalyze(false);
    }
  }

  function applySuggestion(item: any) {
    const row = createAssertionDraftRow({
      assertion_type: item.assertion_type || item.type || 'json_path',
      expression: item.expression || '',
      operator: item.operator || 'eq',
      expected_text:
        item.expected === undefined || item.expected === null
          ? ''
          : typeof item.expected === 'object'
            ? JSON.stringify(item.expected)
            : String(item.expected),
      priority: item.priority || 'P1',
    });
    onAppendAssertions([row]);
    message.success('已追加断言到当前请求');
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
      <Card size="small" title="AI 推荐断言">
        <Space direction="vertical" size={8} style={{ width: '100%' }}>
          <Button
            size="small"
            type="primary"
            icon={<BulbOutlined />}
            loading={loadingAssert}
            disabled={!result?.response}
            onClick={() => void handleRecommendAssertions()}
          >
            基于本次响应生成断言
          </Button>
          {suggested.map((item, idx) => (
            <div
              key={idx}
              style={{
                padding: 8,
                border: '1px solid #e5e7eb',
                borderRadius: 6,
                fontSize: 12,
                display: 'flex',
                flexDirection: 'column',
                gap: 4,
              }}
            >
              <Space size={4} wrap>
                <Tag color="blue" style={{ margin: 0 }}>
                  {item.assertion_type || item.type || 'json_path'}
                </Tag>
                <code>{item.expression || ''}</code>
                <span>{item.operator || 'eq'}</span>
                <strong>{String(item.expected ?? '')}</strong>
              </Space>
              <Button
                size="small"
                type="link"
                icon={<PlusOutlined />}
                style={{ alignSelf: 'flex-start', padding: 0 }}
                onClick={() => applySuggestion(item)}
              >
                添加到断言列表
              </Button>
            </div>
          ))}
        </Space>
      </Card>

      <Card size="small" title="AI 失败诊断">
        <Space direction="vertical" size={8} style={{ width: '100%' }}>
          <Button
            size="small"
            icon={<BugOutlined />}
            loading={loadingAnalyze}
            disabled={!result}
            onClick={() => void handleAnalyzeFailure()}
          >
            分析本次执行结果
          </Button>
          {diagnosis && (
            <Alert
              type={result?.status === 'passed' ? 'success' : 'warning'}
              title="诊断结论"
              description={
                <pre style={{ margin: 0, fontSize: 12, whiteSpace: 'pre-wrap' }}>
                  {diagnosis}
                </pre>
              }
            />
          )}
        </Space>
      </Card>
    </div>
  );
}
