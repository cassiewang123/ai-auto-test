import { useCallback, useEffect, useMemo, useRef, useState, type Key } from 'react';
import {
  Button,
  Empty,
  Form,
  Input,
  InputNumber,
  Popconfirm,
  Select,
  Switch,
  Table,
  Tooltip,
  message,
} from 'antd';
import {
  CheckOutlined,
  DatabaseOutlined,
  DeleteOutlined,
  DownloadOutlined,
  ExperimentOutlined,
  PlayCircleOutlined,
  ReloadOutlined,
  SearchOutlined,
  SyncOutlined,
  UploadOutlined,
} from '@ant-design/icons';
import {
  autoTestApi,
  apiGroupApi,
  environmentApi,
  projectApi,
  type AutoTestCaseFixItem,
  type CodeTableDocument,
} from '../services/api';
import { useIsKeepAliveActive } from '../components/KeepAliveOutlet';
import AutoTestRunDrawer from '../features/auto-test/components/AutoTestRunDrawer';
import ParamAuditDetail from '../features/auto-test/components/ParamAuditDetail';
import {
  ISSUE_CODE_LABELS,
  compactJson,
  formatTimestamp,
  type AnalysisResult,
  type AutoTestRun,
  type EnvironmentOption,
  type GroupOption,
  type PlanItem,
  type ProjectOption,
} from '../features/auto-test/types';
import '../features/auto-test/styles/auto-test-studio.css';

const LAST_SOURCE_PATH_KEY = 'at-last-source-path';

const RUN_STATUS_LABELS: Record<string, string> = {
  queued: '排队中',
  running: '执行中',
  succeeded: '已完成',
  failed: '失败',
};

type PlanFilterKey = 'all' | 'mismatch' | 'valid' | 'unmatched' | 'skipped';

function getErrorMessage(error: unknown) {
  return error instanceof Error ? error.message : '请求失败';
}

function isFormValidationError(error: unknown) {
  return typeof error === 'object' && error !== null && 'errorFields' in error;
}

function readLastSourcePath(): string {
  try {
    return globalThis.localStorage?.getItem(LAST_SOURCE_PATH_KEY) || '';
  } catch {
    return '';
  }
}

function saveLastSourcePath(value: string) {
  try {
    if (value.trim()) {
      globalThis.localStorage?.setItem(LAST_SOURCE_PATH_KEY, value.trim());
    }
  } catch {
    // ignore storage errors
  }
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

const MASKED_PLACEHOLDER = '****';

export function stripMaskedPlaceholders(
  value: unknown,
  prefix = ''
): { value: unknown; maskedPaths: string[] } {
  const maskedPaths: string[] = [];
  if (Array.isArray(value)) {
    const nextList = value.map((item, idx) => {
      const itemPath = prefix ? `${prefix}.${idx}` : String(idx);
      if (item === MASKED_PLACEHOLDER) {
        maskedPaths.push(itemPath);
        return null;
      }
      const sub = stripMaskedPlaceholders(item, itemPath);
      maskedPaths.push(...sub.maskedPaths);
      return sub.value;
    });
    return { value: nextList, maskedPaths };
  }
  if (value && typeof value === 'object') {
    const nextObj: Record<string, unknown> = {};
    for (const [k, v] of Object.entries(value as Record<string, unknown>)) {
      const fieldPath = prefix ? `${prefix}.${k}` : k;
      if (v === MASKED_PLACEHOLDER) {
        maskedPaths.push(fieldPath);
        continue;
      }
      const sub = stripMaskedPlaceholders(v, fieldPath);
      maskedPaths.push(...sub.maskedPaths);
      nextObj[k] = sub.value;
    }
    return { value: nextObj, maskedPaths };
  }
  return { value, maskedPaths };
}

export function toFixItem(plan: PlanItem): AutoTestCaseFixItem | null {
  const audit = plan.param_audit;
  if (!audit) return null;
  const corrected = audit.corrected_request;
  const original = audit.original_request;
  const methodChanged =
    (corrected.method || '').toUpperCase() !==
    (original.method || '').toUpperCase();

  const strippedCorrectedParams = stripMaskedPlaceholders(corrected.params || {});
  const strippedOriginalParams = stripMaskedPlaceholders(original.params || {});
  const paramsChanged =
    JSON.stringify(strippedCorrectedParams.value || {}) !==
    JSON.stringify(strippedOriginalParams.value || {});

  const strippedCorrectedBody = stripMaskedPlaceholders(corrected.body ?? null);
  const strippedOriginalBody = stripMaskedPlaceholders(original.body ?? null);
  const bodyChanged =
    JSON.stringify(strippedCorrectedBody.value ?? null) !==
    JSON.stringify(strippedOriginalBody.value ?? null);

  if (!methodChanged && !paramsChanged && !bodyChanged) return null;
  return {
    case_id: plan.case_id,
    method: methodChanged ? corrected.method : undefined,
    params: paramsChanged
      ? (strippedCorrectedParams.value as Record<string, unknown>)
      : undefined,
    body: bodyChanged ? strippedCorrectedBody.value : undefined,
    update_body: bodyChanged,
    preserved_param_keys:
      paramsChanged && strippedCorrectedParams.maskedPaths.length
        ? strippedCorrectedParams.maskedPaths
        : undefined,
    preserved_body_paths:
      bodyChanged && strippedCorrectedBody.maskedPaths.length
        ? strippedCorrectedBody.maskedPaths
        : undefined,
  };
}

function methodBadge(method?: string) {
  const m = (method || 'GET').toUpperCase();
  return <span className={`at-method is-${m.toLowerCase()}`}>{m}</span>;
}

export default function AutoTestPage() {
  const [form] = Form.useForm();
  const selectedProjectId = Form.useWatch('project_id', form);
  const selectedGroupPath = Form.useWatch('group_path', form);
  const selectedSourcePath = Form.useWatch('source_path', form);
  const selectedDbEnvId = Form.useWatch('db_environment_id', form);
  const selectedApiEnvId = Form.useWatch('api_environment_id', form);
  const selectedCodeTableId = Form.useWatch('code_table_document_id', form);
  const useCorrectedParams = Form.useWatch('use_corrected_params', form) ?? true;

  const [groups, setGroups] = useState<GroupOption[]>([]);
  const [projects, setProjects] = useState<ProjectOption[]>([]);
  const [environments, setEnvironments] = useState<EnvironmentOption[]>([]);
  const [analysis, setAnalysis] = useState<AnalysisResult | null>(null);
  const [analyzing, setAnalyzing] = useState(false);
  const [starting, setStarting] = useState(false);
  const [applyingIds, setApplyingIds] = useState<Set<string>>(new Set());
  const [syncedCaseIds, setSyncedCaseIds] = useState<Set<string>>(new Set());
  const [batchApplying, setBatchApplying] = useState(false);

  const [planFilter, setPlanFilter] = useState<PlanFilterKey>('all');
  const [planKeyword, setPlanKeyword] = useState('');
  const [selectedPlanKeys, setSelectedPlanKeys] = useState<Key[]>([]);

  const [runs, setRuns] = useState<AutoTestRun[]>([]);
  const [runsLoading, setRunsLoading] = useState(false);
  const [runStatusFilter, setRunStatusFilter] = useState<string>('all');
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
    if (typeof autoTestApi.listCodeTables !== 'function') return;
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

  // 运行详情轮询守卫：抽屉关闭、保活标签未激活、页面隐藏时都暂停轮询，恢复后立即补拉一次。
  const keepAliveActive = useIsKeepAliveActive();
  const [pageVisible, setPageVisible] = useState(
    () => typeof document === 'undefined' || document.visibilityState !== 'hidden'
  );
  useEffect(() => {
    const onVisibility = () => setPageVisible(document.visibilityState !== 'hidden');
    document.addEventListener('visibilitychange', onVisibility);
    return () => document.removeEventListener('visibilitychange', onVisibility);
  }, []);
  const shouldPoll = detailOpen && keepAliveActive && pageVisible;
  const activeRunId = activeRun?.id;
  const activeRunInProgress = !!activeRun && ['queued', 'running'].includes(activeRun.status);

  const pollActiveRun = useCallback(
    async (isCurrent: () => boolean) => {
      if (!activeRunId) return;
      try {
        const result = await autoTestApi.getRun(activeRunId);
        if (!isCurrent()) return;
        setActiveRun(result.data);
        if (!['queued', 'running'].includes(result.data.status)) {
          loadRuns();
        }
      } catch {
        // Polling errors are transient; the next tick retries.
      }
    },
    [activeRunId, loadRuns]
  );

  // 恢复轮询（抽屉重新打开 / 标签重新激活 / 页面重新可见）时立即补拉一次
  useEffect(() => {
    if (!shouldPoll || !activeRunInProgress) return;
    let active = true;
    void pollActiveRun(() => active);
    return () => {
      active = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [shouldPoll, activeRunId]);

  useEffect(() => {
    if (!shouldPoll || !activeRun || !activeRunInProgress) {
      return;
    }
    let active = true;
    const timer = globalThis.setInterval(() => {
      void pollActiveRun(() => active);
    }, 2000);
    return () => {
      active = false;
      globalThis.clearInterval(timer);
    };
  }, [activeRun, activeRunInProgress, shouldPoll, pollActiveRun]);

  function buildPayload(overrides?: Partial<{ case_ids: string[] }>) {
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
      use_corrected_params: values.use_corrected_params ?? true,
      ...(overrides?.case_ids ? { case_ids: overrides.case_ids } : {}),
    };
  }

  async function handleAnalyze() {
    try {
      const values = await form.validateFields();
      saveLastSourcePath(values.source_path || '');
      setAnalyzing(true);
      setAnalysis(null);
      setSelectedPlanKeys([]);
      setSyncedCaseIds(new Set());
      setPlanFilter('all');
      setPlanKeyword('');
      const result = await autoTestApi.analyze({
        ...buildPayload(),
        ...values,
      });
      const data: AnalysisResult = result.data;
      setAnalysis(data);
      const runnableIds = (data.plans || [])
        .filter((item) => item.runnable)
        .map((item) => item.case_id);
      setSelectedPlanKeys(runnableIds);
      const mismatchCount =
        data.param_mismatch_count ??
        (data.plans || []).filter((p) => p.param_audit?.status === 'mismatch')
          .length;
      message.success(
        `分析完成：共 ${data.case_count} 个接口，发现 ${mismatchCount} 个传参有误`
      );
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
      const values = await form.validateFields();
      saveLastSourcePath(values.source_path || '');
      if (analysis && effectiveSelectedPlanKeys.length === 0) {
        message.warning('请至少勾选 1 个接口后再开始测试');
        return;
      }
      setStarting(true);
      const chosenIds = analysis ? effectiveSelectedPlanKeys : undefined;
      const result = await autoTestApi.createRun(
        buildPayload(chosenIds ? { case_ids: chosenIds } : undefined)
      );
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

  async function handleApplySingle(plan: PlanItem) {
    const fix = toFixItem(plan);
    if (!fix) {
      message.info('该接口暂无可同步的传参变更');
      return;
    }
    setApplyingIds((prev) => new Set(prev).add(plan.case_id));
    try {
      const res = await autoTestApi.applyFixes({ fixes: [fix] });
      setSyncedCaseIds((prev) => new Set(prev).add(plan.case_id));
      message.success(`已同步 ${res.data.updated_count} 个接口修正，建议重新分析确认`);
    } catch (error: unknown) {
      message.error(getErrorMessage(error));
    } finally {
      setApplyingIds((prev) => {
        const next = new Set(prev);
        next.delete(plan.case_id);
        return next;
      });
    }
  }

  const mismatchFixes = useMemo(() => {
    if (!analysis) return [];
    const list: AutoTestCaseFixItem[] = [];
    for (const plan of analysis.plans) {
      if (syncedCaseIds.has(plan.case_id)) continue;
      if (plan.param_audit?.status !== 'mismatch') continue;
      const fix = toFixItem(plan);
      if (fix) list.push(fix);
    }
    return list;
  }, [analysis, syncedCaseIds]);

  async function handleBatchApplyFixes() {
    if (!mismatchFixes.length) return;
    setBatchApplying(true);
    try {
      const res = await autoTestApi.applyFixes({ fixes: mismatchFixes });
      setSyncedCaseIds((prev) => {
        const next = new Set(prev);
        for (const id of res.data.updated_case_ids || mismatchFixes.map((f) => f.case_id)) {
          next.add(id);
        }
        return next;
      });
      message.success(
        `已批量同步 ${res.data.updated_count} 个接口的源码修正传参，请重新分析确认`
      );
    } catch (error: unknown) {
      message.error(getErrorMessage(error));
    } finally {
      setBatchApplying(false);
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

  // ---- 分析指标与筛选 ----
  const planCounts = useMemo(() => {
    const plans = analysis?.plans || [];
    return {
      all: plans.length,
      mismatch: plans.filter((p) => p.param_audit?.status === 'mismatch').length,
      valid: plans.filter((p) => p.param_audit?.status === 'valid').length,
      unmatched: plans.filter(
        (p) => !p.param_audit || p.param_audit.status === 'unmatched'
      ).length,
      skipped: plans.filter((p) => !p.runnable).length,
    };
  }, [analysis]);

  const filteredPlans = useMemo(() => {
    const plans = analysis?.plans || [];
    const kw = planKeyword.trim().toLowerCase();
    return plans.filter((item) => {
      if (planFilter === 'mismatch' && item.param_audit?.status !== 'mismatch') {
        return false;
      }
      if (planFilter === 'valid' && item.param_audit?.status !== 'valid') {
        return false;
      }
      if (
        planFilter === 'unmatched' &&
        item.param_audit &&
        item.param_audit.status !== 'unmatched'
      ) {
        return false;
      }
      if (planFilter === 'skipped' && item.runnable) {
        return false;
      }
      if (!kw) return true;
      return (
        (item.title || '').toLowerCase().includes(kw) ||
        (item.url || '').toLowerCase().includes(kw) ||
        (item.related_table || '').toLowerCase().includes(kw) ||
        (item.param_audit?.matched_source || '').toLowerCase().includes(kw)
      );
    });
  }, [analysis, planFilter, planKeyword]);

  const filteredRuns = useMemo(() => {
    if (runStatusFilter === 'all') return runs;
    return runs.filter((item) => item.status === runStatusFilter);
  }, [runs, runStatusFilter]);

  // ---- 表格列 ----
  const planColumns = [
    {
      title: '接口',
      key: 'endpoint',
      width: 280,
      render: (_: unknown, record: PlanItem) => (
        <div className="at-ep-cell">
          <span className="at-ep-title">{record.title}</span>
          <div className="at-ep-route">
            {methodBadge(record.method)}
            {record.corrected_method &&
              record.corrected_method.toUpperCase() !==
                record.method.toUpperCase() && (
                <>
                  <span style={{ color: '#94a3b8' }}>→</span>
                  {methodBadge(record.corrected_method)}
                </>
              )}
            <span className="at-ep-url">{record.url}</span>
          </div>
          {record.param_audit?.matched_source && (
            <span className="at-ep-source">
              源码: {record.param_audit.matched_source}
            </span>
          )}
        </div>
      ),
    },
    {
      title: '传参校验',
      key: 'audit',
      width: 170,
      render: (_: unknown, record: PlanItem) => {
        const audit = record.param_audit;
        const isSynced = syncedCaseIds.has(record.case_id);
        if (isSynced) {
          return (
            <div className="at-audit-cell">
              <span className="at-badge is-synced">
                <CheckOutlined /> 已同步修正
              </span>
            </div>
          );
        }
        if (!audit || audit.status === 'unmatched') {
          return (
            <div className="at-audit-cell">
              <span className="at-badge">未匹配源码</span>
              {audit?.data_enriched && (
                <span className="at-issue-summary">已用库表/码表补齐</span>
              )}
            </div>
          );
        }
        if (audit.status === 'valid') {
          return (
            <div className="at-audit-cell">
              <span className="at-badge is-valid">传参正确</span>
              {audit.warning_count > 0 && (
                <span className="at-issue-summary">
                  {audit.warning_count} 处示例值已替换
                </span>
              )}
            </div>
          );
        }
        const firstIssue = audit.issues.find((i) => i.severity === 'error');
        return (
          <div className="at-audit-cell">
            <span className="at-badge is-mismatch">
              {audit.error_count} 处有误
            </span>
            {firstIssue && (
              <span className="at-issue-summary">
                {ISSUE_CODE_LABELS[firstIssue.code] || firstIssue.code} ·{' '}
                {firstIssue.field}
              </span>
            )}
          </div>
        );
      },
    },
    {
      title: '关联表与来源',
      key: 'table',
      width: 150,
      render: (_: unknown, record: PlanItem) => (
        <div className="at-ep-cell">
          {record.related_table ? (
            <span className="at-mono-compact">{record.related_table}</span>
          ) : (
            <span style={{ color: '#94a3b8', fontSize: 12 }}>未匹配</span>
          )}
          <span className="at-ep-source">
            {record.write_like ? '写操作' : '读操作'}
            {record.param_audit?.field_diffs.length
              ? ` · 调整 ${record.param_audit.field_diffs.length} 项`
              : ''}
          </span>
        </div>
      ),
    },
    {
      title: '修正与造数摘要',
      key: 'data',
      render: (_: unknown, record: PlanItem) => (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
          {Object.keys(record.generated_variables || {}).length > 0 && (
            <span className="at-mono-compact">
              变量: {compactJson(record.generated_variables, 100)}
            </span>
          )}
          <span className="at-mono-compact">
            参数: {compactJson(record.request_data?.params, 90)}
          </span>
          {record.request_data?.body !== undefined &&
            record.request_data?.body !== null && (
              <span className="at-mono-compact">
                Body: {compactJson(record.request_data?.body, 110)}
              </span>
            )}
        </div>
      ),
    },
    {
      title: '执行状态',
      key: 'runnable',
      width: 110,
      render: (_: unknown, record: PlanItem) =>
        record.runnable ? (
          <span className="at-badge is-valid">可执行</span>
        ) : (
          <div className="at-audit-cell">
            <span className="at-badge is-skipped">跳过</span>
            {record.skip_reason && (
              <span className="at-issue-summary">{record.skip_reason}</span>
            )}
          </div>
        ),
    },
  ];

  const runColumns = [
    {
      title: '运行',
      key: 'name',
      render: (_: unknown, record: AutoTestRun) => (
        <div className="at-ep-cell">
          <Button
            type="link"
            className="at-link-btn"
            onClick={() => openRun(record)}
          >
            {record.name}
          </Button>
          <span className="at-ep-source">{record.group_path}</span>
        </div>
      ),
    },
    {
      title: '状态',
      dataIndex: 'status',
      width: 96,
      render: (value: string) => (
        <span className={`at-badge is-${value}`}>
          {RUN_STATUS_LABELS[value] || value}
        </span>
      ),
    },
    {
      title: '结果',
      width: 240,
      render: (_: unknown, record: AutoTestRun) => {
        const s = record.summary;
        if (!s) return <span style={{ color: '#94a3b8' }}>-</span>;
        return (
          <div className="at-run-counts">
            <span className="at-count-pass">{s.passed || 0} 通过</span>
            <span className="at-count-fail">{s.failed || 0} 失败</span>
            <span className="at-count-skip">{s.skipped || 0} 跳过</span>
            {(s.param_fixed_count || 0) > 0 && (
              <span className="at-count-fix">· 修正 {s.param_fixed_count} 处</span>
            )}
          </div>
        );
      },
    },
    {
      title: '创建时间',
      dataIndex: 'created_at',
      width: 164,
      render: (value?: string) => (
        <span style={{ color: '#56606b', fontSize: 12 }}>
          {formatTimestamp(value)}
        </span>
      ),
    },
    {
      title: '操作',
      key: 'actions',
      width: 140,
      render: (_: unknown, record: AutoTestRun) => (
        <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
          <Button
            size="small"
            icon={<DownloadOutlined />}
            disabled={['queued', 'running'].includes(record.status)}
            onClick={() => exportRun(record)}
          >
            导出
          </Button>
          <Popconfirm
            title="删除这条测试记录？"
            onConfirm={() => removeRun(record.id)}
          >
            <Button size="small" danger icon={<DeleteOutlined />} />
          </Popconfirm>
        </div>
      ),
    },
  ];

  const readinessItems = [
    {
      label: '接口分组',
      ready: Boolean(selectedGroupPath),
      value: selectedGroupPath || '尚未选择',
    },
    {
      label: '模块源码目录',
      ready: Boolean(selectedSourcePath?.trim()),
      value: selectedSourcePath?.trim() || '尚未填写',
    },
    {
      label: '数据库环境',
      ready: Boolean(selectedDbEnvId),
      value:
        dbEnvironments.find((e) => e.id === selectedDbEnvId)?.name || '尚未选择',
    },
    {
      label: '接口环境',
      ready: Boolean(selectedApiEnvId),
      value:
        apiEnvironments.find((e) => e.id === selectedApiEnvId)?.name || '尚未选择',
    },
  ];

  const validPlanIdSet = useMemo(
    () => new Set((analysis?.plans || []).map((item) => item.case_id)),
    [analysis]
  );
  const effectiveSelectedPlanKeys = useMemo(
    () =>
      selectedPlanKeys
        .map(String)
        .filter((id) => validPlanIdSet.has(id)),
    [selectedPlanKeys, validPlanIdSet]
  );
  const emptyAnalyzedSelection =
    Boolean(analysis) && effectiveSelectedPlanKeys.length === 0;

  const startLabel = !analysis
    ? '开始测试'
    : emptyAnalyzedSelection
      ? '开始测试 (0)'
      : effectiveSelectedPlanKeys.length < analysis.plans.length
        ? `开始测试 (${effectiveSelectedPlanKeys.length})`
        : '开始测试';

  return (
    <div className="at-shell">
      <header className="at-header">
        <div className="at-header-main">
          <h1 className="at-title">自动造数测试</h1>
          <p className="at-subtitle">
            结合项目源码与数据库样例校验现有接口传参，自动修正错误参数并造数执行测试
          </p>
        </div>
        <div className="at-header-actions">
          <Button
            icon={<ReloadOutlined />}
            onClick={loadRuns}
            loading={runsLoading}
          >
            刷新记录
          </Button>
          <Tooltip
            title={
              emptyAnalyzedSelection
                ? '请至少勾选 1 个接口后再开始测试'
                : undefined
            }
          >
            <span>
              <Button
                className="at-btn-primary"
                icon={<PlayCircleOutlined />}
                loading={starting}
                disabled={emptyAnalyzedSelection}
                onClick={handleStartRun}
              >
                {startLabel}
              </Button>
            </span>
          </Tooltip>
        </div>
      </header>

      <div className="at-grid">
        {/* 左栏：配置面板 */}
        <section className="at-card at-config-card">
          <Form
            form={form}
            layout="vertical"
            className="at-config-form"
            initialValues={{
              max_cases: 100,
              use_corrected_params: true,
              source_path: readLastSourcePath(),
            }}
            onValuesChange={(changedValues) => {
              if ('project_id' in changedValues || 'group_path' in changedValues) {
                setAnalysis(null);
                setSelectedPlanKeys([]);
                setSyncedCaseIds(new Set());
              }
            }}
          >
            <div className="at-section">
              <div className="at-section-title">
                <span>测试范围</span>
              </div>
              <Form.Item name="project_id" label="项目">
                <Select
                  allowClear
                  placeholder="全部项目"
                  options={projects.map((item) => ({
                    value: item.id,
                    label: item.name,
                  }))}
                />
              </Form.Item>
              <Form.Item
                name="group_path"
                label="接口分组"
                rules={[{ required: true, message: '请选择接口分组' }]}
              >
                <Select
                  showSearch
                  optionFilterProp="label"
                  placeholder="选择待校验分组"
                  options={groups.map((item) => ({
                    value: item.path,
                    label: `${item.path} (${item.case_count})`,
                  }))}
                />
              </Form.Item>
              <div className="at-field-row">
                <Form.Item name="name" label="运行名称">
                  <Input placeholder="例如：SWGD 参数库回归" maxLength={256} />
                </Form.Item>
                <Form.Item name="max_cases" label="最多接口数">
                  <InputNumber min={1} max={500} style={{ width: '100%' }} />
                </Form.Item>
              </div>
            </div>

            <div className="at-section">
              <div className="at-section-title">
                <span>源码与环境</span>
              </div>
              <Form.Item
                name="source_path"
                label="模块源码目录"
                rules={[{ required: true, message: '请填写模块源码目录' }]}
              >
                <Input placeholder="例如：/path/to/swgd-module" />
              </Form.Item>
              <div className="at-field-row-even">
                <Form.Item
                  name="db_environment_id"
                  label="数据库环境"
                  rules={[{ required: true, message: '请选择数据库环境' }]}
                >
                  <Select
                    placeholder="选择库环境"
                    options={dbEnvironments.map((item) => ({
                      value: item.id,
                      label: `${item.name} (${item.db_config?.db_type || 'db'})`,
                    }))}
                  />
                </Form.Item>
                <Form.Item
                  name="api_environment_id"
                  label="接口环境"
                  rules={[{ required: true, message: '请选择接口环境' }]}
                >
                  <Select
                    placeholder="选择接口环境"
                    options={apiEnvironments.map((item) => ({
                      value: item.id,
                      label: item.name,
                    }))}
                  />
                </Form.Item>
              </div>
            </div>

            <div className="at-section">
              <div className="at-section-title">
                <span>码表与策略</span>
              </div>
              <div className="at-code-table-row">
                <Form.Item
                  name="code_table_document_id"
                  label="码表文档（可选）"
                >
                  <Select
                    allowClear
                    placeholder="不上传则只用数据库样例"
                    loading={codeTablesLoading}
                    options={codeTableOptions}
                  />
                </Form.Item>
              </div>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <Button
                  size="small"
                  icon={<UploadOutlined />}
                  loading={uploadingCodeTable}
                  onClick={() => codeTableInputRef.current?.click()}
                >
                  上传码表
                </Button>
                {selectedCodeTableId && (
                  <Button
                    size="small"
                    danger
                    icon={<DeleteOutlined />}
                    onClick={handleDeleteCodeTable}
                  >
                    删除
                  </Button>
                )}
                <input
                  ref={codeTableInputRef}
                  type="file"
                  accept=".xlsx,.xlsm,.csv,.docx"
                  style={{ display: 'none' }}
                  onChange={handleCodeTableFile}
                />
              </div>
              {selectedCodeTable ? (
                <div className="at-chip-active">
                  <span className="at-chip-active-text">
                    已应用：{selectedCodeTable.filename}（
                    {selectedCodeTable.sheet_count} 表 /{' '}
                    {selectedCodeTable.variable_count} 字段）
                  </span>
                </div>
              ) : (
                <span className="at-hint">
                  支持 xlsx / csv / docx；申报单位编号、关区代码等真实码值优先取自文档
                </span>
              )}

              <div className="at-switch-row">
                <div className="at-switch-label">
                  <strong>按源码自动修正错误传参</strong>
                  <span>
                    {useCorrectedParams
                      ? '执行测试时自动应用源码修正后的参数与造数'
                      : '仅分析校验，执行测试时保留用例原始传参'}
                  </span>
                </div>
                <Form.Item
                  name="use_corrected_params"
                  valuePropName="checked"
                  noStyle
                >
                  <Switch size="small" />
                </Form.Item>
              </div>
            </div>

            <div className="at-config-footer">
              <Button
                block
                icon={<SearchOutlined />}
                loading={analyzing}
                onClick={handleAnalyze}
              >
                分析数据与校验传参
              </Button>
            </div>
          </Form>
        </section>

        {/* 右栏：传参校验工作区 + 运行记录 */}
        <div className="at-workspace-col">
          <section className="at-card">
            <div className="at-card-header">
              <h2 className="at-card-title">
                <ExperimentOutlined style={{ color: '#0f766e' }} />
                传参校验与造数方案
              </h2>
              {analysis && (
                <div className="at-card-meta">
                  <span>{analysis.source.scanned_files} 个源码文件</span>
                  <span>{analysis.source.endpoint_count} 条路由</span>
                  <span>{analysis.source.dto_count ?? 0} 个模型</span>
                  <span>
                    {analysis.database.table_count} 张表（{analysis.database.db_type}）
                  </span>
                </div>
              )}
            </div>

            {!analysis ? (
              <div className="at-readiness">
                <div className="at-readiness-grid">
                  {readinessItems.map((item) => (
                    <div
                      key={item.label}
                      className={`at-ready-item ${item.ready ? 'is-ready' : ''}`}
                    >
                      <span className="at-ready-dot">
                        {item.ready ? <CheckOutlined /> : ''}
                      </span>
                      <div className="at-ready-text">
                        <strong>{item.label}</strong>
                        <span>{item.value}</span>
                      </div>
                    </div>
                  ))}
                </div>
                <div className="at-flow-steps">
                  <div className="at-flow-step">
                    <strong>1. 扫描契约与库表</strong>
                    <span>
                      解析 Controller / FastAPI 路由、DTO 校验约束及数据库样例行
                    </span>
                  </div>
                  <div className="at-flow-step">
                    <strong>2. 核对并修正传参</strong>
                    <span>
                      定位方法错误、Query/Body 错配、缺必填、字段名偏移与未知字段
                    </span>
                  </div>
                  <div className="at-flow-step">
                    <strong>3. 造数执行与回写</strong>
                    <span>
                      按码表 → 数据库 → 源码默认值造数测试，支持一键同步修正到用例
                    </span>
                  </div>
                </div>
              </div>
            ) : (
              <>
                <div className="at-filter-strip">
                  <div className="at-filter-pills">
                    <button
                      type="button"
                      className={`at-pill ${planFilter === 'all' ? 'is-active' : ''}`}
                      onClick={() => setPlanFilter('all')}
                    >
                      全部 {planCounts.all}
                    </button>
                    <button
                      type="button"
                      className={`at-pill ${
                        planFilter === 'mismatch' ? 'is-active is-danger' : ''
                      }`}
                      onClick={() => setPlanFilter('mismatch')}
                    >
                      <span className="at-pill-dot is-mismatch" />
                      传参有误 {planCounts.mismatch}
                    </button>
                    <button
                      type="button"
                      className={`at-pill ${planFilter === 'valid' ? 'is-active' : ''}`}
                      onClick={() => setPlanFilter('valid')}
                    >
                      <span className="at-pill-dot is-valid" />
                      传参正确 {planCounts.valid}
                    </button>
                    <button
                      type="button"
                      className={`at-pill ${
                        planFilter === 'unmatched' ? 'is-active' : ''
                      }`}
                      onClick={() => setPlanFilter('unmatched')}
                    >
                      <span className="at-pill-dot is-unmatched" />
                      未匹配源码 {planCounts.unmatched}
                    </button>
                    <button
                      type="button"
                      className={`at-pill ${
                        planFilter === 'skipped' ? 'is-active is-warn' : ''
                      }`}
                      onClick={() => setPlanFilter('skipped')}
                    >
                      <span className="at-pill-dot is-skipped" />
                      跳过 {planCounts.skipped}
                    </button>
                  </div>
                  <span style={{ fontSize: 12, color: '#64748b' }}>
                    已选 {effectiveSelectedPlanKeys.length} / {analysis.plans.length} 个接口
                  </span>
                </div>

                <div className="at-toolbar">
                  <div className="at-toolbar-left">
                    <Input
                      allowClear
                      size="small"
                      prefix={<SearchOutlined style={{ color: '#94a3b8' }} />}
                      placeholder="搜索接口 / URL / 表名 / Controller"
                      style={{ width: 260 }}
                      value={planKeyword}
                      onChange={(e) => setPlanKeyword(e.target.value)}
                    />
                  </div>
                  <div className="at-toolbar-right">
                    <Popconfirm
                      title={`确认将 ${mismatchFixes.length} 个传参有误接口的源码修正写回用例？`}
                      description="回写会保留接口变更历史，不会删除现有断言。"
                      disabled={mismatchFixes.length === 0}
                      onConfirm={handleBatchApplyFixes}
                    >
                      <Button
                        size="small"
                        icon={<SyncOutlined />}
                        disabled={mismatchFixes.length === 0}
                        loading={batchApplying}
                      >
                        同步修正到用例 ({mismatchFixes.length})
                      </Button>
                    </Popconfirm>
                  </div>
                </div>

                {(analysis.source.warnings.length > 0 ||
                  analysis.database.warnings.length > 0) && (
                  <div className="at-warning-bar">
                    {[
                      ...analysis.source.warnings,
                      ...analysis.database.warnings,
                    ].join('；')}
                  </div>
                )}

                <div className="at-table-wrap">
                  <Table
                    rowKey="case_id"
                    size="small"
                    columns={planColumns}
                    dataSource={filteredPlans}
                    rowSelection={{
                      selectedRowKeys: effectiveSelectedPlanKeys,
                      preserveSelectedRowKeys: true,
                      onChange: (keys) =>
                        setSelectedPlanKeys(
                          keys.map(String).filter((id) => validPlanIdSet.has(id))
                        ),
                    }}
                    locale={{
                      emptyText: <Empty description="当前筛选下没有匹配的接口" />,
                    }}
                    pagination={{ pageSize: 10, showSizeChanger: true }}
                    scroll={{ x: 980 }}
                    expandable={{
                      expandedRowRender: (record) => (
                        <ParamAuditDetail
                          plan={record}
                          synced={syncedCaseIds.has(record.case_id)}
                          applying={applyingIds.has(record.case_id)}
                          onApplySingle={handleApplySingle}
                        />
                      ),
                    }}
                  />
                </div>
              </>
            )}
          </section>

          <section className="at-card">
            <div className="at-card-header">
              <h2 className="at-card-title">
                <DatabaseOutlined style={{ color: '#475569' }} />
                运行记录
              </h2>
              <div className="at-filter-pills">
                {[
                  { key: 'all', label: '全部' },
                  { key: 'succeeded', label: '已完成' },
                  { key: 'failed', label: '失败' },
                  { key: 'running', label: '执行中' },
                ].map((item) => (
                  <button
                    key={item.key}
                    type="button"
                    className={`at-pill ${
                      runStatusFilter === item.key ? 'is-active' : ''
                    }`}
                    onClick={() => setRunStatusFilter(item.key)}
                  >
                    {item.label}
                  </button>
                ))}
              </div>
            </div>
            <div className="at-table-wrap">
              <Table
                rowKey="id"
                size="small"
                loading={runsLoading}
                columns={runColumns}
                dataSource={filteredRuns}
                locale={{
                  emptyText: <Empty description="暂无自动造数测试记录" />,
                }}
                pagination={{ pageSize: 10 }}
                scroll={{ x: 760 }}
              />
            </div>
          </section>
        </div>
      </div>

      <AutoTestRunDrawer
        open={detailOpen}
        loading={detailLoading}
        run={activeRun}
        onClose={() => setDetailOpen(false)}
        onExport={exportRun}
      />
    </div>
  );
}
