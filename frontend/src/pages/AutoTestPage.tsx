import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Alert,
  Button,
  Card,
  Col,
  Descriptions,
  Drawer,
  Empty,
  Form,
  Input,
  InputNumber,
  Popconfirm,
  Row,
  Select,
  Space,
  Statistic,
  Table,
  Tabs,
  Tag,
  Typography,
  message,
} from 'antd';
import {
  DatabaseOutlined,
  DeleteOutlined,
  DownloadOutlined,
  ExperimentOutlined,
  PlayCircleOutlined,
  ReloadOutlined,
  SearchOutlined,
  UploadOutlined,
} from '@ant-design/icons';
import {
  autoTestApi,
  apiGroupApi,
  environmentApi,
  projectApi,
} from '../services/api';
import type { CodeTableDocument } from '../services/api';
import '../styles/auto-test-workspace.css';

const { Text, Title } = Typography;

interface EnvironmentOption {
  id: string;
  name: string;
  base_url: string;
  db_config?: { db_type?: string } | null;
  is_active?: boolean;
}

interface ProjectOption {
  id: string;
  name: string;
}

interface GroupOption {
  id: string;
  path: string;
  name: string;
  case_count: number;
}

interface PlanItem {
  case_id: string;
  title: string;
  group_path?: string | null;
  method: string;
  url: string;
  related_table?: string | null;
  generated_variables: Record<string, unknown>;
  request_data?: { params?: Record<string, unknown>; body?: unknown };
  path_values: Record<string, string>;
  unresolved_variables: string[];
  write_like: boolean;
  runnable: boolean;
  skip_reason?: string | null;
}

interface AnalysisResult {
  source: {
    source_path: string;
    scanned_files: number;
    endpoint_count: number;
    entity_count: number;
    warnings: string[];
  };
  database: {
    db_type: string;
    table_count: number;
    tables: Array<{ name: string; columns: unknown[]; primary_key: string[] }>;
    warnings: string[];
  };
  case_count: number;
  runnable_count: number;
  write_like_count: number;
  plans: PlanItem[];
}

interface CaseResult {
  case_id: string;
  title: string;
  method: string;
  url: string;
  status: string;
  related_table?: string | null;
  generated_variables?: Record<string, unknown>;
  request?: Record<string, unknown>;
  response?: { status_code?: number; elapsed?: number; body_preview?: unknown } | null;
  assertions?: Array<{ passed?: boolean; message?: string }>;
  db_assertions?: Array<{ name?: string; passed?: boolean; error?: string }>;
  error?: string | null;
  skip_reason?: string | null;
  duration?: number;
}

interface RunSummary {
  total?: number;
  passed?: number;
  failed?: number;
  error?: number;
  skipped?: number;
  duration?: number;
}

interface AutoTestRun {
  id: string;
  name: string;
  group_path: string;
  status: string;
  progress?: string | null;
  summary?: RunSummary | null;
  error_message?: string | null;
  created_at?: string;
  finished_at?: string | null;
  report?: {
    analysis?: AnalysisResult;
    execution?: {
      summary: RunSummary;
      results: CaseResult[];
    };
  } | null;
}

const statusMeta: Record<string, { color: string; label: string }> = {
  queued: { color: 'blue', label: '排队中' },
  running: { color: 'processing', label: '执行中' },
  succeeded: { color: 'green', label: '已完成' },
  failed: { color: 'red', label: '失败' },
  passed: { color: 'green', label: '通过' },
  skipped: { color: 'gold', label: '跳过' },
  error: { color: 'volcano', label: '错误' },
};

function statusTag(value?: string) {
  const meta = statusMeta[value || ''] || { color: 'default', label: value || '-' };
  return <Tag color={meta.color}>{meta.label}</Tag>;
}

function compactJson(value: unknown) {
  const text = JSON.stringify(value || {});
  return text.length > 180 ? `${text.slice(0, 180)}...` : text;
}

function JsonDetail({ title, value }: { title: string; value: unknown }) {
  return (
    <div className="auto-test-detail-block">
      <Text strong>{title}</Text>
      <pre>{JSON.stringify(value || {}, null, 2)}</pre>
    </div>
  );
}

function getErrorMessage(error: unknown) {
  return error instanceof Error ? error.message : '请求失败';
}

function isFormValidationError(error: unknown) {
  return (
    typeof error === 'object' &&
    error !== null &&
    'errorFields' in error
  );
}

async function downloadRunReport(run: AutoTestRun) {
  const blob = await autoTestApi.exportReport(run.id);
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = `自动造数测试报告_${run.id.slice(0, 8)}.xlsx`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

export default function AutoTestPage() {
  const [form] = Form.useForm();
  const selectedProjectId = Form.useWatch('project_id', form);
  const selectedCodeTableId = Form.useWatch('code_table_document_id', form);
  const [groups, setGroups] = useState<GroupOption[]>([]);
  const [projects, setProjects] = useState<ProjectOption[]>([]);
  const [environments, setEnvironments] = useState<EnvironmentOption[]>([]);
  const [analysis, setAnalysis] = useState<AnalysisResult | null>(null);
  const [analyzing, setAnalyzing] = useState(false);
  const [starting, setStarting] = useState(false);
  const [runs, setRuns] = useState<AutoTestRun[]>([]);
  const [runsLoading, setRunsLoading] = useState(false);
  const [activeRun, setActiveRun] = useState<AutoTestRun | null>(null);
  const [detailOpen, setDetailOpen] = useState(false);
  const [detailLoading, setDetailLoading] = useState(false);
  const [codeTables, setCodeTables] = useState<CodeTableDocument[]>([]);
  const [codeTablesLoading, setCodeTablesLoading] = useState(false);
  const [uploadingCodeTable, setUploadingCodeTable] = useState(false);
  const codeTableInputRef = useRef<HTMLInputElement | null>(null);

  const selectedCodeTable = useMemo(
    () => codeTables.find((item) => item.id === selectedCodeTableId) || null,
    [codeTables, selectedCodeTableId]
  );
  const codeTableOptions = useMemo(
    () =>
      codeTables.map((item) => ({
        value: item.id,
        label: `${item.filename}（${item.sheet_count} 表 / ${item.variable_count} 字段）`,
      })),
    [codeTables]
  );

  const dbEnvironments = useMemo(
    () =>
      environments.filter(
        (item) => item.is_active !== false && Boolean(item.db_config?.db_type)
      ),
    [environments]
  );
  const apiEnvironments = useMemo(
    () => environments.filter((item) => item.is_active !== false),
    [environments]
  );

  const loadCodeTables = useCallback(async () => {
    setCodeTablesLoading(true);
    try {
      const result = await autoTestApi.listCodeTables();
      setCodeTables(result.data || []);
    } catch (error: unknown) {
      message.error(getErrorMessage(error));
    } finally {
      setCodeTablesLoading(false);
    }
  }, []);

  async function handleCodeTableFile(
    event: React.ChangeEvent<HTMLInputElement>
  ) {
    const file = event.target.files?.[0];
    event.target.value = '';
    if (!file) return;
    setUploadingCodeTable(true);
    try {
      const result = await autoTestApi.uploadCodeTable(file);
      const document = result.data;
      setCodeTables((previous) => [document, ...previous]);
      form.setFieldValue('code_table_document_id', document.id);
      message.success(
        `码表已解析：${document.sheet_count} 张表，${document.variable_count} 个可用字段`
      );
      if (document.warnings?.length) {
        message.warning(document.warnings.join('；'));
      }
    } catch (error: unknown) {
      message.error(getErrorMessage(error));
    } finally {
      setUploadingCodeTable(false);
    }
  }

  async function handleDeleteCodeTable() {
    if (!selectedCodeTableId) return;
    try {
      await autoTestApi.deleteCodeTable(selectedCodeTableId);
      setCodeTables((previous) =>
        previous.filter((item) => item.id !== selectedCodeTableId)
      );
      form.setFieldValue('code_table_document_id', undefined);
      message.success('已删除码表文档');
    } catch (error: unknown) {
      message.error(getErrorMessage(error));
    }
  }

  const loadReferences = useCallback(async () => {
    try {
      const [projectResult, environmentResult] = await Promise.all([
        projectApi.listAll(),
        environmentApi.list({ page: 1, page_size: 100 }),
      ]);
      setProjects(projectResult.data || []);
      setEnvironments(environmentResult.data || []);
    } catch (error: unknown) {
      message.error(getErrorMessage(error));
    }
  }, []);

  const loadGroups = useCallback(async () => {
    try {
      const result = await apiGroupApi.list({
        project_id: selectedProjectId || undefined,
      });
      setGroups(result.groups || []);
    } catch (error: unknown) {
      message.error(getErrorMessage(error));
    }
  }, [selectedProjectId]);

  const loadRuns = useCallback(async () => {
    setRunsLoading(true);
    try {
      const result = await autoTestApi.listRuns({
        page: 1,
        page_size: 50,
        project_id: selectedProjectId || undefined,
      });
      setRuns(result.data || []);
    } catch (error: unknown) {
      message.error(getErrorMessage(error));
    } finally {
      setRunsLoading(false);
    }
  }, [selectedProjectId]);

  useEffect(() => {
    loadReferences();
  }, [loadReferences]);

  useEffect(() => {
    loadGroups();
  }, [loadGroups]);

  useEffect(() => {
    loadRuns();
  }, [loadRuns]);

  useEffect(() => {
    loadCodeTables();
  }, [loadCodeTables]);

  useEffect(() => {
    if (!activeRun || !['queued', 'running'].includes(activeRun.status)) {
      return;
    }
    let active = true;
    const timer = globalThis.setInterval(async () => {
      try {
        const result = await autoTestApi.getRun(activeRun.id);
        if (!active) return;
        setActiveRun(result.data);
        if (!['queued', 'running'].includes(result.data.status)) {
          loadRuns();
        }
      } catch {
        // Polling errors are transient; the next tick retries.
      }
    }, 2000);
    return () => {
      active = false;
      globalThis.clearInterval(timer);
    };
  }, [activeRun, loadRuns]);

  function buildPayload() {
    const values = form.getFieldsValue();
    return {
      name: values.name?.trim() || undefined,
      group_path: values.group_path,
      source_path: values.source_path?.trim(),
      db_environment_id: values.db_environment_id,
      api_environment_id: values.api_environment_id,
      project_id: values.project_id || null,
      max_cases: values.max_cases || 100,
      code_table_document_id: values.code_table_document_id || null,
    };
  }

  async function handleAnalyze() {
    try {
      const values = await form.validateFields();
      setAnalyzing(true);
      setAnalysis(null);
      const result = await autoTestApi.analyze({
        ...buildPayload(),
        ...values,
      });
      setAnalysis(result.data);
      message.success(`分析完成，共 ${result.data.case_count} 个接口`);
    } catch (error: unknown) {
      if (!isFormValidationError(error)) {
        message.error(getErrorMessage(error));
      }
    } finally {
      setAnalyzing(false);
    }
  }

  async function handleStartRun() {
    try {
      await form.validateFields();
      setStarting(true);
      const result = await autoTestApi.createRun(buildPayload());
      setActiveRun(result.data);
      setDetailOpen(true);
      await loadRuns();
      message.success('自动造数测试已提交');
    } catch (error: unknown) {
      if (!isFormValidationError(error)) {
        message.error(getErrorMessage(error));
      }
    } finally {
      setStarting(false);
    }
  }

  async function openRun(run: AutoTestRun) {
    setDetailOpen(true);
    setDetailLoading(true);
    try {
      const result = await autoTestApi.getRun(run.id);
      setActiveRun(result.data);
    } catch (error: unknown) {
      message.error(getErrorMessage(error));
    } finally {
      setDetailLoading(false);
    }
  }

  async function removeRun(runId: string) {
    try {
      await autoTestApi.deleteRun(runId);
      message.success('已删除');
      if (activeRun?.id === runId) {
        setDetailOpen(false);
        setActiveRun(null);
      }
      loadRuns();
    } catch (error: unknown) {
      message.error(getErrorMessage(error));
    }
  }

  async function exportRun(run: AutoTestRun) {
    try {
      await downloadRunReport(run);
    } catch (error: unknown) {
      message.error(getErrorMessage(error));
    }
  }

  const analysisColumns = [
    {
      title: '接口',
      key: 'title',
      width: 300,
      render: (_: unknown, record: PlanItem) => (
        <Space orientation="vertical" size={0}>
          <Text strong>{record.title}</Text>
          <Text type="secondary" code>
            {record.method} {record.url}
          </Text>
        </Space>
      ),
    },
    {
      title: '关联表',
      dataIndex: 'related_table',
      width: 180,
      render: (value: string | null | undefined) =>
        value ? <Text code>{value}</Text> : <Text type="secondary">未匹配</Text>,
    },
    {
      title: '测试数据',
      dataIndex: 'generated_variables',
      render: (
        value: Record<string, unknown>,
        record: PlanItem
      ) => (
        <Space orientation="vertical" size={2}>
          <Text className="auto-test-generated-data">
            自动生成: {compactJson(value)}
          </Text>
          <Text className="auto-test-generated-data">
            请求数据: {compactJson(record.request_data)}
          </Text>
        </Space>
      ),
    },
    {
      title: '执行',
      key: 'runnable',
      width: 90,
      render: (_: unknown, record: PlanItem) =>
        record.runnable ? <Tag color="green">可执行</Tag> : <Tag>跳过</Tag>,
    },
    {
      title: '类型',
      dataIndex: 'write_like',
      width: 80,
      render: (value: boolean) =>
        value ? <Tag color="orange">写</Tag> : <Tag color="blue">读</Tag>,
    },
    {
      title: '说明',
      key: 'reason',
      width: 250,
      render: (_: unknown, record: PlanItem) =>
        record.skip_reason || <Text type="secondary">-</Text>,
    },
  ];

  const resultColumns = [
    {
      title: '接口',
      key: 'title',
      width: 340,
      render: (_: unknown, record: CaseResult) => (
        <Space orientation="vertical" size={0}>
          <Text strong>{record.title}</Text>
          <Text type="secondary" code>
            {record.method} {record.url}
          </Text>
        </Space>
      ),
    },
    {
      title: '状态',
      dataIndex: 'status',
      width: 90,
      render: (value: string) => statusTag(value),
    },
    {
      title: 'HTTP',
      width: 80,
      render: (_: unknown, record: CaseResult) =>
        record.response?.status_code ?? '-',
    },
    {
      title: '关联表',
      dataIndex: 'related_table',
      width: 160,
      render: (value?: string | null) => value || '-',
    },
    {
      title: '生成数据',
      dataIndex: 'generated_variables',
      render: (value?: Record<string, unknown>) => compactJson(value),
    },
    {
      title: '耗时(s)',
      dataIndex: 'duration',
      width: 90,
      render: (value?: number) => (value == null ? '-' : value.toFixed(3)),
    },
    {
      title: '失败原因',
      key: 'error',
      width: 280,
      render: (_: unknown, record: CaseResult) =>
        record.error || record.skip_reason || '-',
    },
  ];

  const runColumns = [
    {
      title: '运行',
      key: 'name',
      render: (_: unknown, record: AutoTestRun) => (
        <Space orientation="vertical" size={0}>
          <Button type="link" className="auto-test-link" onClick={() => openRun(record)}>
            {record.name}
          </Button>
          <Text type="secondary">{record.group_path}</Text>
        </Space>
      ),
    },
    {
      title: '状态',
      dataIndex: 'status',
      width: 100,
      render: (value: string) => statusTag(value),
    },
    {
      title: '结果',
      width: 220,
      render: (_: unknown, record: AutoTestRun) => {
        const summary = record.summary;
        return summary ? (
          <Space size={4} wrap>
            <Tag color="green">{summary.passed || 0} 通过</Tag>
            <Tag color="red">{summary.failed || 0} 失败</Tag>
            <Tag color="gold">{summary.skipped || 0} 跳过</Tag>
          </Space>
        ) : (
          <Text type="secondary">-</Text>
        );
      },
    },
    {
      title: '创建时间',
      dataIndex: 'created_at',
      width: 180,
    },
    {
      title: '操作',
      key: 'actions',
      width: 160,
      render: (_: unknown, record: AutoTestRun) => (
        <Space>
          <Button
            size="small"
            icon={<DownloadOutlined />}
            disabled={['queued', 'running'].includes(record.status)}
            onClick={() => exportRun(record)}
          >
            导出
          </Button>
          <Popconfirm title="删除这条测试记录？" onConfirm={() => removeRun(record.id)}>
            <Button size="small" danger icon={<DeleteOutlined />} />
          </Popconfirm>
        </Space>
      ),
    },
  ];

  const results = activeRun?.report?.execution?.results || [];
  const summary = activeRun?.report?.execution?.summary || activeRun?.summary;

  return (
    <div className="auto-test-page">
      <div className="auto-test-heading">
        <div>
          <Title level={4}>自动造数测试</Title>
        </div>
        <Space>
          <Button icon={<ReloadOutlined />} onClick={loadRuns} loading={runsLoading}>
            刷新记录
          </Button>
          <Button type="primary" icon={<PlayCircleOutlined />} loading={starting} onClick={handleStartRun}>
            开始测试
          </Button>
        </Space>
      </div>

      <Card className="auto-test-config" variant="borderless">
        <Form
          form={form}
          layout="vertical"
          initialValues={{ max_cases: 100 }}
        >
          <Row gutter={16}>
            <Col xs={24} lg={8}>
              <Form.Item name="name" label="运行名称">
                <Input placeholder="例如：SWGD 参数库回归" maxLength={256} />
              </Form.Item>
            </Col>
            <Col xs={24} lg={8}>
              <Form.Item name="project_id" label="项目">
                <Select allowClear options={projects.map((item) => ({ value: item.id, label: item.name }))} />
              </Form.Item>
            </Col>
            <Col xs={24} lg={8}>
              <Form.Item name="group_path" label="接口分组" rules={[{ required: true, message: '请选择接口分组' }]}>
                <Select
                  showSearch
                  optionFilterProp="label"
                  options={groups.map((item) => ({
                    value: item.path,
                    label: `${item.path} (${item.case_count})`,
                  }))}
                />
              </Form.Item>
            </Col>
            <Col xs={24} lg={12}>
              <Form.Item name="source_path" label="模块源码目录" rules={[{ required: true, message: '请填写模块源码目录' }]}>
                <Input placeholder="例如：E:\\project\\server" />
              </Form.Item>
            </Col>
            <Col xs={24} md={12} lg={6}>
              <Form.Item name="db_environment_id" label="数据库环境" rules={[{ required: true, message: '请选择数据库环境' }]}>
                <Select
                  options={dbEnvironments.map((item) => ({
                    value: item.id,
                    label: `${item.name} (${item.db_config?.db_type || 'db'})`,
                  }))}
                />
              </Form.Item>
            </Col>
            <Col xs={24} md={12} lg={6}>
              <Form.Item name="api_environment_id" label="接口环境" rules={[{ required: true, message: '请选择接口环境' }]}>
                <Select
                  options={apiEnvironments.map((item) => ({
                    value: item.id,
                    label: item.name,
                  }))}
                />
              </Form.Item>
            </Col>
            <Col xs={12} md={8} lg={4}>
              <Form.Item name="max_cases" label="最多接口数">
                <InputNumber min={1} max={500} style={{ width: '100%' }} />
              </Form.Item>
            </Col>
            <Col xs={24} md={8} lg={6}>
              <Form.Item label=" ">
                <Button block icon={<SearchOutlined />} loading={analyzing} onClick={handleAnalyze}>
                  分析数据
                </Button>
              </Form.Item>
            </Col>
            <Col xs={24} lg={12}>
              <Form.Item
                name="code_table_document_id"
                label="码表文档（可选）"
                extra="上传含真实码值的 xlsx / csv / docx；接口需要的申报单位编号、关区代码等将优先取自文档"
              >
                <Select
                  allowClear
                  placeholder="不上传则只用数据库样例"
                  loading={codeTablesLoading}
                  options={codeTableOptions}
                  notFoundContent={
                    <Button
                      type="link"
                      size="small"
                      icon={<UploadOutlined />}
                      loading={uploadingCodeTable}
                      onClick={() => codeTableInputRef.current?.click()}
                    >
                      上传码表文档
                    </Button>
                  }
                />
              </Form.Item>
            </Col>
            <Col xs={24} md={12} lg={6}>
              <Form.Item label=" ">
                <Space>
                  <Button
                    icon={<UploadOutlined />}
                    loading={uploadingCodeTable}
                    onClick={() => codeTableInputRef.current?.click()}
                  >
                    上传码表
                  </Button>
                  {selectedCodeTableId && (
                    <Button
                      danger
                      icon={<DeleteOutlined />}
                      onClick={handleDeleteCodeTable}
                    >
                      删除
                    </Button>
                  )}
                </Space>
                <input
                  ref={codeTableInputRef}
                  type="file"
                  accept=".xlsx,.xlsm,.csv,.docx"
                  style={{ display: 'none' }}
                  onChange={handleCodeTableFile}
                />
              </Form.Item>
            </Col>
          </Row>
        </Form>
      </Card>

      {selectedCodeTable && (
        <Alert
          type="info"
          showIcon
          message={`已应用码表文档：${selectedCodeTable.filename}`}
          description={`${selectedCodeTable.sheet_count} 张表 / ${selectedCodeTable.total_rows} 行 / ${selectedCodeTable.variable_count} 个可用字段。造数时优先使用文档中的真实码值。`}
        />
      )}

      {analysis && (
        <section className="auto-test-analysis">
          <div className="auto-test-stats">
            <Statistic title="接口用例" value={analysis.case_count} />
            <Statistic title="可执行" value={analysis.runnable_count} />
            <Statistic title="写接口" value={analysis.write_like_count} />
            <Statistic title="源码路由" value={analysis.source.endpoint_count} />
            <Statistic title="数据库表" value={analysis.database.table_count} />
          </div>
          <div className="auto-test-table-panel">
            <div className="auto-test-panel-title">
              <Space>
                <ExperimentOutlined />
                <Text strong>数据生成计划</Text>
              </Space>
              <Space size={8}>
                <Tag>{analysis.source.scanned_files} 个源码文件</Tag>
                <Tag>{analysis.database.db_type}</Tag>
              </Space>
            </div>
            <Table
              rowKey="case_id"
              size="small"
              columns={analysisColumns}
              dataSource={analysis.plans}
              pagination={{ pageSize: 10, showSizeChanger: true }}
              scroll={{ x: 1200 }}
              expandable={{
                expandedRowRender: (record) => (
                  <div className="auto-test-detail-grid">
                    <JsonDetail title="请求参数" value={record.request_data?.params} />
                    <JsonDetail title="请求体" value={record.request_data?.body} />
                    <JsonDetail title="自动生成变量" value={record.generated_variables} />
                    <JsonDetail title="路径变量" value={record.path_values} />
                  </div>
                ),
              }}
            />
          </div>
          {(analysis.source.warnings.length > 0 || analysis.database.warnings.length > 0) && (
            <Alert
              type="warning"
              showIcon
              message="分析告警"
              description={[...analysis.source.warnings, ...analysis.database.warnings].join('；')}
            />
          )}
        </section>
      )}

      <div className="auto-test-table-panel auto-test-history">
        <div className="auto-test-panel-title">
          <Space>
            <DatabaseOutlined />
            <Text strong>运行记录</Text>
          </Space>
        </div>
        <Table
          rowKey="id"
          size="small"
          loading={runsLoading}
          columns={runColumns}
          dataSource={runs}
          locale={{ emptyText: <Empty description="暂无自动造数测试记录" /> }}
          pagination={{ pageSize: 10 }}
          scroll={{ x: 820 }}
        />
      </div>

      <Drawer
        title={activeRun?.name || '测试详情'}
        size="min(1180px, 94vw)"
        open={detailOpen}
        onClose={() => setDetailOpen(false)}
        extra={
          activeRun && (
            <Button
              icon={<DownloadOutlined />}
              disabled={['queued', 'running'].includes(activeRun.status)}
              onClick={() => exportRun(activeRun)}
            >
              导出报告
            </Button>
          )
        }
      >
        {detailLoading ? (
          <Text type="secondary">加载中...</Text>
        ) : activeRun ? (
          <Tabs
            items={[
              {
                key: 'summary',
                label: '概览',
                children: (
                  <Space orientation="vertical" size={18} style={{ width: '100%' }}>
                    <Descriptions bordered size="small" column={2}>
                      <Descriptions.Item label="状态">{statusTag(activeRun.status)}</Descriptions.Item>
                      <Descriptions.Item label="分组">{activeRun.group_path}</Descriptions.Item>
                      <Descriptions.Item label="进度">{activeRun.progress || '-'}</Descriptions.Item>
                      <Descriptions.Item label="错误">{activeRun.error_message || '-'}</Descriptions.Item>
                    </Descriptions>
                    {summary && (
                      <div className="auto-test-stats">
                        <Statistic title="总数" value={summary.total || 0} />
                        <Statistic title="通过" value={summary.passed || 0} />
                        <Statistic title="失败" value={summary.failed || 0} />
                        <Statistic title="错误" value={summary.error || 0} />
                        <Statistic title="跳过" value={summary.skipped || 0} />
                        <Statistic title="耗时(s)" value={summary.duration || 0} precision={2} />
                      </div>
                    )}
                  </Space>
                ),
              },
              {
                key: 'cases',
                label: `接口明细 (${results.length})`,
                children: (
                  <Table
                    rowKey={(record: CaseResult) => `${record.case_id}-${record.url}`}
                    size="small"
                    columns={resultColumns}
                    dataSource={results}
                    pagination={{ pageSize: 20, showSizeChanger: true }}
                    scroll={{ x: 1400 }}
                    expandable={{
                      expandedRowRender: (record) => (
                        <div className="auto-test-detail-grid">
                          <JsonDetail title="实际请求" value={record.request} />
                          <JsonDetail title="响应" value={record.response} />
                          <JsonDetail title="接口断言" value={record.assertions} />
                          <JsonDetail title="数据库断言" value={record.db_assertions} />
                        </div>
                      ),
                    }}
                  />
                ),
              },
              {
                key: 'generated',
                label: '生成数据',
                children: (
                  <Table
                    rowKey="case_id"
                    size="small"
                    columns={analysisColumns.slice(0, 5)}
                    dataSource={activeRun.report?.analysis?.plans || []}
                    pagination={{ pageSize: 20 }}
                    scroll={{ x: 1100 }}
                  />
                ),
              },
            ]}
          />
        ) : null}
      </Drawer>
    </div>
  );
}
