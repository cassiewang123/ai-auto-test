import { useEffect, useMemo, useRef, useState } from 'react';
import {
  Card,
  Table,
  Tag,
  Space,
  Button,
  Input,
  InputNumber,
  Tree,
  message,
  Empty,
  Badge,
  Select,
  Modal,
  Form,
  Popconfirm,
  Progress,
  Timeline,
  Spin,
  Segmented,
  Dropdown,
  Tooltip,
  Row,
  Col,
  Divider,
} from 'antd';
import {
  ApiOutlined,
  ReloadOutlined,
  PlayCircleOutlined,
  FolderOutlined,
  SearchOutlined,
  PlusOutlined,
  UploadOutlined,
  PaperClipOutlined,
  FileOutlined,
  CloseOutlined,
  CopyOutlined,
  DeleteOutlined,
  DragOutlined,
  ThunderboltOutlined,
  HistoryOutlined,
  DownloadOutlined,
  FilterOutlined,
  EditOutlined,
  MoreOutlined,
} from '@ant-design/icons';
import { useNavigate, useSearchParams } from 'react-router-dom';
import type { CSSProperties, KeyboardEvent as ReactKeyboardEvent, PointerEvent as ReactPointerEvent, ReactNode } from 'react';
import {
  testCaseApi,
  executionApi,
  projectApi,
  changeLogApi,
  historyApi,
  apiGroupApi,
} from '../services/api';
import type { CallHistoryRecord, ExecutionResultData } from '../services/api';
import type {
  TestCase,
  Project,
  ProjectCreate,
  TestCaseCreate,
  TestCaseUpdate,
} from '../types';
import JsonEditor from '../components/JsonEditor';
import ExecutionResultView from '../components/ExecutionResultView';
import { useWorkspace } from '../contexts/WorkspaceContext';
import { formatBodyForForm, isNonJsonContentType, jsonFormValidator, parseJsonText } from '../utils/json';
import { matchesGroupPath, splitGroupPath } from '../utils/groupPath';
import { buildGroupSelectOptions } from '../utils/apiModules';
import {
  ASSERTION_OPERATORS,
  ASSERTION_TYPES,
  assertionDefaults,
  assertionToFormValue,
  assertionTypeMeta,
  assertionsFromFormValues,
} from '../utils/assertions';
import '../styles/api-workspace.css';

const methodColor: Record<string, string> = {
  GET: 'green', POST: 'orange', PUT: 'blue', PATCH: 'purple', DELETE: 'red',
};

const statusBadge: Record<string, string> = {
  passed: '#52c41a',
  failed: '#ff4d4f',
  error: '#faad14',
};

/**
 * 手动设置的颜色 = 该接口的执行状态。
 *
 * 需求：把接口标成绿色就等同于"通过"，标成红色就等同于"失败"，
 * 颜色与筛选状态必须是同一个维度，不能再分成"标记"和"状态"两套。
 * 因此 color_tag 直接复用状态值（passed / failed / error / skipped），
 * 覆盖自动判定的结果；清除后回到按最近执行结果自动判定。
 */
const MANUAL_COLORS: Array<{
  key: string;
  status: string;
  label: string;
  color: string;
}> = [
  { key: 'green', status: 'passed', label: '绿色（通过）', color: '#52c41a' },
  { key: 'red', status: 'failed', label: '红色（失败）', color: '#ff4d4f' },
  { key: 'yellow', status: 'error', label: '黄色（错误）', color: '#faad14' },
  { key: 'gray', status: 'skipped', label: '灰色（跳过）', color: '#bfbfbf' },
];

/** 颜色 key -> 等效的执行状态. */
const colorToStatus: Record<string, string> = Object.fromEntries(
  MANUAL_COLORS.map((item) => [item.key, item.status])
);

/**
 * 计算一条接口的最终状态：手动颜色优先，其次最近执行结果。
 *
 * 颜色筛选与状态筛选共用这个结果，避免"显示绿色却被失败筛出来"的矛盾。
 */
function resolveCaseStatus(
  colorTag: string | null | undefined,
  autoStatus: string | null | undefined
): string {
  if (colorTag && colorToStatus[colorTag]) return colorToStatus[colorTag];
  return autoStatus || '';
}

/** 把状态筛选值解析成展示用的颜色与文案. */
function describeStatusFilterValue(value: string): {
  color: string;
  label: string;
} {
  if (value === 'none') return { color: '#d9d9d9', label: '未执行' };
  return {
    color: statusBadge[value] || '#d9d9d9',
    label: statusLabel[value] || value,
  };
}

const statusLabel: Record<string, string> = {
  passed: '通过',
  failed: '失败',
  error: '错误',
  skipped: '跳过',
  queued: '排队中',
  running: '执行中',
  cancelled: '已取消',
};

const METHODS = ['GET', 'POST', 'PUT', 'PATCH', 'DELETE'];

const SIDEBAR_WIDTH_KEY = 'airetest.api-list.sidebar-width';
const SIDEBAR_DEFAULT_WIDTH = 300;
const SIDEBAR_MIN_WIDTH = 220;
const SIDEBAR_MAX_WIDTH = 720;
/** 右侧详情区至少保留的宽度，拖拽时据此限制目录宽度 */
const DETAIL_MIN_WIDTH = 420;

function clampSidebarWidth(width: number, maxWidth: number): number {
  return Math.min(Math.max(width, SIDEBAR_MIN_WIDTH), Math.max(maxWidth, SIDEBAR_MIN_WIDTH));
}

function historyToExecutionResult(record: CallHistoryRecord): ExecutionResultData {
  const responseText =
    record.response_text ||
    (typeof record.response_body === 'string'
      ? record.response_body
      : record.response_body != null
        ? JSON.stringify(record.response_body, null, 2)
        : '');
  return {
    test_case_id: record.test_case_id || '',
    status: record.status,
    duration: record.duration,
    request: {
      method: record.method,
      url: record.url,
      headers: record.headers || {},
      params: record.params || {},
      body: record.body,
    },
    response:
      record.status_code != null
        ? {
            status_code: record.status_code,
            headers: record.response_headers || {},
            body: record.response_body ?? responseText,
            elapsed: record.duration,
            text: responseText,
          }
        : null,
    assertion_results: record.assertion_results || [],
    extracted_variables: [],
    error_message: record.error_message,
    executed_at: record.executed_at,
  };
}

function readStoredSidebarWidth(): number {
  try {
    const stored = Number(window.localStorage.getItem(SIDEBAR_WIDTH_KEY));
    return Number.isFinite(stored) && stored > 0 ? stored : SIDEBAR_DEFAULT_WIDTH;
  } catch {
    return SIDEBAR_DEFAULT_WIDTH;
  }
}

interface TestCaseAssertionFormValue {
  assertion_type: string;
  expression?: string;
  operator: string;
  expected_text?: string;
  priority?: string;
  order?: number;
}

interface CaseFileItem {
  field: string;
  filename: string;
  content_type: string;
  size: number;
  content_base64: string;
  content?: string;
}

const MAX_CASE_FILE_BYTES = 10 * 1024 * 1024;
// 与后端 TestCase.timeout 的默认值保持一致
const DEFAULT_CASE_TIMEOUT_SECONDS = 300;

function readFileAsBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const result = String(reader.result || '');
      resolve(result.includes(',') ? result.slice(result.indexOf(',') + 1) : result);
    };
    reader.onerror = () => reject(reader.error || new Error('文件读取失败'));
    reader.readAsDataURL(file);
  });
}

interface TestCaseFormValues {
  title: string;
  method: string;
  url: string;
  group_path?: string;
  project_id?: string;
  headers?: string;
  params?: string;
  body?: string;
  timeout?: number;
  retry_count?: number;
  retry_interval?: number;
  assertions?: TestCaseAssertionFormValue[];
}

function hasContent(value: unknown): boolean {
  if (value === null || value === undefined || value === '') return false;
  if (Array.isArray(value)) return value.length > 0;
  if (typeof value === 'object') return Object.keys(value).length > 0;
  return true;
}

function formatJson(value: unknown): string {
  if (!hasContent(value)) return '';
  try {
    return JSON.stringify(value, null, 2);
  } catch {
    return String(value);
  }
}

export default function ApiListPage() {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const {
    projects: workspaceProjects,
    selectedProjectId: workspaceProjectId,
    setSelectedProjectId: setWorkspaceProjectId,
    selectedEnvironmentId,
  } = useWorkspace();
  const [cases, setCases] = useState<TestCase[]>([]);
  const [projects, setProjects] = useState<Project[]>([]);
  const [loading, setLoading] = useState(false);
  const [search, setSearch] = useState('');
  const [executingId, setExecutingId] = useState<string | null>(null);
  const [lastResults, setLastResults] = useState<Record<string, string>>({});
  const [recentResults, setRecentResults] = useState<Record<string, CallHistoryRecord>>({});
  const casesRequestId = useRef(0);
  const recentResultsRequestId = useRef(0);
  const [queryProjectInitialized, setQueryProjectInitialized] = useState(false);
  const [projectModalOpen, setProjectModalOpen] = useState(false);
  const [creatingProject, setCreatingProject] = useState(false);
  const [projectForm] = Form.useForm<ProjectCreate>();

  // 行选择
  const [selectedRowKeys, setSelectedRowKeys] = useState<string[]>([]);
  const [batchModalOpen, setBatchModalOpen] = useState(false);
  // 批量执行弹窗里「按分组选择」的模式：追加到当前选择 / 替换当前选择
  const [batchSelectionMode, setBatchSelectionMode] = useState<'append' | 'replace'>(
    'append'
  );
  // 弹窗里当前筛选展示的模块（只影响下方列表显示哪些接口，不影响已选）
  const [batchViewGroupPath, setBatchViewGroupPath] = useState<string | undefined>();
  const [batchExecuting, setBatchExecuting] = useState(false);
  const [batchResults, setBatchResults] = useState<{
    visible: boolean;
    total: number;
    passed: number;
    failed: number;
    error: number;
    results: any[];
  } | null>(null);
  const [batchDetail, setBatchDetail] = useState<{
    title: string;
    loading: boolean;
    result: ExecutionResultData | null;
  } | null>(null);

  // 单次执行结果
  const [singleResult, setSingleResult] = useState<{
    visible: boolean;
    title: string;
    result: ExecutionResultData;
  } | null>(null);

  // 新建用例
  const [caseModalOpen, setCaseModalOpen] = useState(false);
  const [creatingCase, setCreatingCase] = useState(false);
  const [editingCase, setEditingCase] = useState<TestCase | null>(null);
  const [caseForm] = Form.useForm<TestCaseFormValues>();
  const caseHeadersText = Form.useWatch('headers', caseForm);
  const caseRawBody = isNonJsonContentType(caseHeadersText);
  const [caseFiles, setCaseFiles] = useState<CaseFileItem[]>([]);

  // 移动到项目及其分组
  const [moveModalOpen, setMoveModalOpen] = useState(false);
  const [moveTargetId, setMoveTargetId] = useState<string>('');
  const [moveCaseGroupTarget, setMoveCaseGroupTarget] = useState<string>('');
  const [moveGroupPaths, setMoveGroupPaths] = useState<string[]>([]);
  const [moveGroupsLoading, setMoveGroupsLoading] = useState(false);
  const [moving, setMoving] = useState(false);

  // 视图模式：表格 / 树形目录
  const [viewMode, setViewMode] = useState<'table' | 'tree'>('tree');
  const [methodFilter, setMethodFilter] = useState<string>('');
  const [groupFilter, setGroupFilter] = useState<string>('');
  // 按最近执行结果（目录树里的颜色）多选筛选；空数组表示全部状态
  const [statusFilter, setStatusFilter] = useState<string[]>([]);
  // 左侧目录宽度：可拖拽调整，并记住上次的宽度
  const [sidebarWidth, setSidebarWidth] = useState<number>(readStoredSidebarWidth);
  const [sidebarDragging, setSidebarDragging] = useState(false);
  const [workspaceWidth, setWorkspaceWidth] = useState(0);
  const [workspaceHeight, setWorkspaceHeight] = useState<number>();
  const workspaceRef = useRef<HTMLDivElement>(null);
  const stopSidebarResizeRef = useRef<(() => void) | null>(null);

  useEffect(() => {
    try {
      window.localStorage.setItem(SIDEBAR_WIDTH_KEY, String(sidebarWidth));
    } catch {
      // 隐私模式等场景无法写入时，仅本次会话生效
    }
  }, [sidebarWidth]);
  // 树形视图选中的分组路径
  const [selectedGroupPath, setSelectedGroupPath] = useState<string>('');
  // 显式维护的分组（含由接口推导出的分组），用于下拉与目录树
  const [apiGroups, setApiGroups] = useState<any[]>([]);
  // 新建/编辑分组弹窗
  const [groupModalOpen, setGroupModalOpen] = useState(false);
  const [editingGroup, setEditingGroup] = useState<any | null>(null);
  const [groupSaving, setGroupSaving] = useState(false);
  const [groupForm] = Form.useForm();
  const [selectedCaseId, setSelectedCaseId] = useState<string>(
    () => searchParams.get('case_id') || ''
  );
  const [selectedTreeKey, setSelectedTreeKey] = useState<string>(
    () => searchParams.get('case_id') || ''
  );
  // 移动到分组（右键菜单）
  const [moveGroupModalOpen, setMoveGroupModalOpen] = useState(false);
  const [moveGroupSource, setMoveGroupSource] = useState<string>('');
  const [moveGroupTarget, setMoveGroupTarget] = useState<string>('');
  const [movingGroup, setMovingGroup] = useState(false);

  // 变更历史
  const [changeLogOpen, setChangeLogOpen] = useState(false);
  const [changeLogLoading, setChangeLogLoading] = useState(false);
  const [changeLogs, setChangeLogs] = useState<any[]>([]);

  // 执行历史：某条用例的历次调用记录（与「历史」按钮的变更日志区分开）
  const [execHistoryOpen, setExecHistoryOpen] = useState(false);
  const [execHistoryLoading, setExecHistoryLoading] = useState(false);
  const [execHistoryCaseTitle, setExecHistoryCaseTitle] = useState('');
  const [execHistoryRows, setExecHistoryRows] = useState<any[]>([]);
  // 执行历史详情：点某一行后加载该次调用的完整请求/响应
  const [execHistoryDetail, setExecHistoryDetail] = useState<any | null>(null);
  const [execHistoryDetailLoading, setExecHistoryDetailLoading] =
    useState(false);

  const selectedProjectId = workspaceProjectId || '';

  // 首次进入时允许 URL 中的 project_id 覆盖已保存的工作区项目。
  useEffect(() => {
    if (queryProjectInitialized) return;
    const pid = searchParams.get('project_id');
    if (pid && pid !== workspaceProjectId) {
      setWorkspaceProjectId(pid);
    }
    setQueryProjectInitialized(true);
  }, [
    queryProjectInitialized,
    searchParams,
    setWorkspaceProjectId,
    workspaceProjectId,
  ]);

  // 顶部工作区切换项目时同步当前页面 URL，保留接口定位参数。
  useEffect(() => {
    if (!queryProjectInitialized) return;
    const currentProjectId = searchParams.get('project_id') || '';
    if (currentProjectId === selectedProjectId) return;

    const nextParams = new URLSearchParams(searchParams);
    if (selectedProjectId) {
      nextParams.set('project_id', selectedProjectId);
    } else {
      nextParams.delete('project_id');
    }
    nextParams.delete('case_id');
    setSearchParams(nextParams, { replace: true });
    setSelectedCaseId('');
    setSelectedTreeKey('');
  }, [
    queryProjectInitialized,
    searchParams,
    selectedProjectId,
    setSearchParams,
  ]);

  useEffect(() => {
    if (workspaceProjects.length > 0) {
      setProjects(workspaceProjects);
    }
  }, [workspaceProjects]);

  async function loadProjects() {
    try {
      const res = await projectApi.listAll();
      setProjects(res.data || []);
    } catch (e: any) {
      message.error(e.message);
    }
  }

  async function loadGroups() {
    try {
      const params = selectedProjectId ? { project_id: selectedProjectId } : {};
      const res: any = await apiGroupApi.list(params);
      setApiGroups(res.groups || []);
    } catch (e: any) {
      // 分组加载失败不阻断接口列表
      message.error(e.message);
    }
  }

  async function loadData() {
    const requestId = ++casesRequestId.current;
    setLoading(true);
    try {
      const params: { page: number; page_size: number; project_id?: string } = {
        page: 1,
        page_size: 500,
      };
      if (selectedProjectId) params.project_id = selectedProjectId;
      const firstPage = await testCaseApi.list(params);
      const allCases = [...(firstPage.data || [])];
      const total = Number(firstPage.total ?? allCases.length);
      const pageCount = Math.ceil(total / params.page_size);
      for (let page = 2; page <= pageCount; page += 1) {
        if (requestId !== casesRequestId.current) return;
        const nextPage = await testCaseApi.list({ ...params, page });
        allCases.push(...(nextPage.data || []));
        if (requestId !== casesRequestId.current) return;
      }
      if (requestId === casesRequestId.current) {
        setCases(allCases);
      }
      // 接口变化后重新拉取分组（推导分组与计数会随之变化）
      await loadGroups();
    } catch (e: any) {
      if (requestId === casesRequestId.current) {
        message.error(e.message);
      }
    } finally {
      if (requestId === casesRequestId.current) {
        setLoading(false);
      }
    }
  }

  // ---- 分组管理 ----
  function openCreateGroup(parentPath = '') {
    setEditingGroup(null);
    groupForm.resetFields();
    groupForm.setFieldsValue({ name: '', parent_path: parentPath || '', description: '' });
    setGroupModalOpen(true);
  }

  function openEditGroup(group: any) {
    setEditingGroup(group);
    groupForm.setFieldsValue({
      name: group.name,
      parent_path: group.parent_path || '',
      description: group.description || '',
    });
    setGroupModalOpen(true);
  }

  async function handleSaveGroup() {
    const values = await groupForm.validateFields();
    setGroupSaving(true);
    try {
      if (editingGroup) {
        let targetId: string = editingGroup.id;
        // 推导分组尚未落库，先登记为正式分组再重命名
        if (String(targetId).startsWith('derived::')) {
          const created: any = await apiGroupApi.create({
            name: editingGroup.name,
            parent_path: editingGroup.parent_path || null,
            project_id: selectedProjectId || null,
          });
          targetId = created.data.id;
        }
        await apiGroupApi.update(targetId, {
          name: values.name,
          parent_path: values.parent_path || null,
          description: values.description || null,
        });
        message.success('分组已更新，相关接口分组已同步');
      } else {
        await apiGroupApi.create({
          name: values.name,
          parent_path: values.parent_path || null,
          description: values.description || null,
          project_id: selectedProjectId || null,
        });
        message.success('分组已创建');
      }
      setGroupModalOpen(false);
      await loadData();
    } catch (e: any) {
      message.error(e.message);
    } finally {
      setGroupSaving(false);
    }
  }

  async function handleSetColorTag(
    record: TestCase,
    colorKey: string
  ): Promise<void> {
    try {
      const next = colorKey || null;
      await testCaseApi.update(record.id, { color_tag: next });
      // 就地更新，避免整页重新拉取导致目录展开状态丢失
      setCases((prev) =>
        prev.map((item) =>
          item.id === record.id ? { ...item, color_tag: next } : item
        )
      );
      message.success(
        next
          ? `状态已设为「${
              statusLabel[colorToStatus[next] || ''] || next
            }」，筛选和统计会同步更新`
          : '已清除颜色，状态恢复按最近执行结果判定'
      );
    } catch (error: unknown) {
      message.error(error instanceof Error ? error.message : '设置颜色失败');
    }
  }

  async function handleDeleteGroup(group: any) {
    if (String(group.id).startsWith('derived::')) {
      message.info('该分组由接口分组路径决定，请先删除或移动其中接口');
      return;
    }
    try {
      const res: any = await apiGroupApi.remove(group.id);
      message.success(
        `分组已删除${res.data?.moved_cases ? `，${res.data.moved_cases} 个接口已移到上级分组` : ''}`
      );
      await loadData();
    } catch (e: any) {
      message.error(e.message);
    }
  }

  async function loadRecentResults() {
    const requestId = ++recentResultsRequestId.current;
    try {
      // 只需「每条用例最近一次的状态」，用精简摘要接口：
      // /history 会带上完整请求/响应体，实测 100 条达 16.86MB，
      // 多开几个标签页就会撞上前端 30 秒超时。
      const latestByCase: Record<string, CallHistoryRecord> = {};
      // 项目内已执行用例可能超过单页上限（如 698 个接口），必须分页拉全，
      // 否则只保留最近执行的前 N 条，较早执行的用例刷新后状态颜色全部丢失。
      const pageSize = 500;
      const maxPages = 100;
      for (let pageIndex = 0; pageIndex < maxPages; pageIndex += 1) {
        if (requestId !== recentResultsRequestId.current) return;
        const res = await historyApi.recentSummary({
          limit: pageSize,
          offset: pageIndex * pageSize,
          project_id: selectedProjectId || undefined,
        });
        const rows = res.data || [];
        rows.forEach((record) => {
          if (record.test_case_id && !latestByCase[record.test_case_id]) {
            latestByCase[record.test_case_id] = record as CallHistoryRecord;
          }
        });
        if (rows.length < pageSize) break;
        if (requestId !== recentResultsRequestId.current) return;
      }
      if (requestId === recentResultsRequestId.current) {
        setRecentResults(latestByCase);
      }
    } catch {
      if (requestId === recentResultsRequestId.current) {
        setRecentResults({});
      }
    }
  }

  useEffect(() => {
    loadProjects();
  }, []);

  useEffect(() => {
    loadData();
    loadRecentResults();
    setSelectedRowKeys([]);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedProjectId]);

  useEffect(() => {
    let cancelled = false;
    if (!moveModalOpen || !moveTargetId || moveTargetId === '__none__') {
      setMoveGroupPaths([]);
      setMoveCaseGroupTarget('');
      setMoveGroupsLoading(false);
      return () => { cancelled = true; };
    }

    setMoveGroupsLoading(true);
    apiGroupApi
      .list({ project_id: moveTargetId })
      .then((res) => {
        if (!cancelled) {
          setMoveGroupPaths(
            (res.groups || [])
              .map((group: any) => group.path)
              .filter(Boolean)
          );
        }
      })
      .catch((e: any) => {
        if (!cancelled) message.error(e.message);
      })
      .finally(() => {
        if (!cancelled) setMoveGroupsLoading(false);
      });

    return () => { cancelled = true; };
  }, [moveModalOpen, moveTargetId]);

  // 切换项目时更新 URL
  function handleProjectChange(value: string) {
    setWorkspaceProjectId(value || null);
  }

  const projectNameMap = useMemo(
    () => new Map(projects.map((project) => [project.id, project])),
    [projects]
  );

  // 分组下拉：接口中出现的 group_path + 显式维护/推导出的分组（含空分组）
  const groupOptions = Array.from(
    new Set([
      ...cases.map((item) => item.group_path || '').filter(Boolean),
      ...apiGroups.map((item: any) => item.path),
    ])
  ).sort((left, right) => left.localeCompare(right));

  const moveGroupOptions = buildGroupSelectOptions(moveGroupPaths, {
    includeEmpty: true,
    emptyLabel: '不指定分组（未分组）',
  }).map((option) => ({ value: option.value, label: option.display }));

  const filtered = useMemo(
    () =>
      cases.filter((c) => {
        if (methodFilter && c.method !== methodFilter) return false;
        // 选中分组时包含其下所有子分组，避免父级模块显示 0 个接口
        if (groupFilter && !matchesGroupPath(c.group_path, groupFilter)) {
          return false;
        }
        if (statusFilter.length > 0) {
          // 手动颜色会覆盖自动状态，二者必须用同一口径判断，
          // 否则会出现「选了失败却列出绿色接口」的矛盾
          const status =
            resolveCaseStatus(
              c.color_tag,
              lastResults[c.id] || recentResults[c.id]?.status
            ) || 'none';
          // 命中任一已选状态即保留；none 表示「从未执行」
          if (!statusFilter.includes(status)) {
            return false;
          }
        }
        if (!search) return true;
        const s = search.toLowerCase();
        return (
          c.title.toLowerCase().includes(s) ||
          c.url.toLowerCase().includes(s) ||
          (c.group_path || '').toLowerCase().includes(s)
        );
      }),
    [
      cases,
      groupFilter,
      methodFilter,
      search,
      statusFilter,
      lastResults,
      recentResults,
    ]
  );

  /** 各状态数量：手动颜色已折算为对应状态，与筛选口径一致 */
  const statusCounts = useMemo(() => {
    const counts: Record<string, number> = {
      passed: 0,
      failed: 0,
      error: 0,
      skipped: 0,
      none: 0,
    };
    cases.forEach((c) => {
      const status =
        resolveCaseStatus(
          c.color_tag,
          lastResults[c.id] || recentResults[c.id]?.status
        ) || 'none';
      counts[status] = (counts[status] || 0) + 1;
    });
    return counts;
  }, [cases, lastResults, recentResults]);

  const selectedCase = useMemo(
    () => filtered.find((item) => item.id === selectedCaseId) || filtered[0] || null,
    [filtered, selectedCaseId]
  );

  useEffect(() => {
    if (!selectedCase) {
      setSelectedTreeKey('');
      return;
    }
    if (!filtered.some((item) => item.id === selectedCaseId)) {
      setSelectedCaseId(selectedCase.id);
      setSelectedTreeKey(selectedCase.id);
    }
  }, [filtered, selectedCase, selectedCaseId]);

  function selectCase(record: TestCase) {
    setSelectedCaseId(record.id);
    setSelectedTreeKey(record.id);
    setSelectedGroupPath(record.group_path || '');
    const nextParams = new URLSearchParams(searchParams);
    nextParams.set('case_id', record.id);
    setSearchParams(nextParams, { replace: true });
  }

  function selectGroup(groupPath: string) {
    setSelectedGroupPath(groupPath);
    setSelectedTreeKey(`group::${groupPath}`);
    const groupCase = filtered.find((record) => {
      const recordPath = record.group_path || '';
      return groupPath
        ? recordPath === groupPath || recordPath.startsWith(`${groupPath}/`)
        : recordPath === '';
    });
    setSelectedCaseId(groupCase?.id || '');

    const nextParams = new URLSearchParams(searchParams);
    if (groupCase) {
      nextParams.set('case_id', groupCase.id);
    } else {
      nextParams.delete('case_id');
    }
    setSearchParams(nextParams, { replace: true });
  }

  function caseNode(c: TestCase): GroupTreeNode {
    return {
      title: (
        <Space>
          <Tag color={methodColor[c.method] || 'default'} style={{ margin: 0, minWidth: 50, textAlign: 'center' }}>
            {c.method}
          </Tag>
          <span>{c.title}</span>
          <span style={{ color: '#9ca3af', fontSize: 12 }}>{c.url}</span>
        </Space>
      ),
      key: c.id,
      isLeaf: true,
      caseData: c,
    };
  }

  // ---- 树形目录视图：从 group_path 解析多级分组树 ----
  interface GroupTreeNode {
    title: ReactNode;
    key: string;
    children?: GroupTreeNode[];
    isLeaf?: boolean;
    caseData?: TestCase;
  }

  // 构建 group_path 分层树（extraPaths 用于展示尚无接口的空分组）
  function buildGroupTree(list: TestCase[], extraPaths: string[] = []): GroupTreeNode[] {
    // 将 group_path 按 "/" 拆分，构建嵌套结构
    const root: Record<string, any> = {};
    const noGroup: TestCase[] = [];

    // 先铺开分组路径，保证空分组也能出现在目录树中
    extraPaths.forEach((gp) => {
      const parts = gp.split('/').map((p) => p.trim()).filter(Boolean);
      let node = root;
      parts.forEach((part) => {
        if (!node[part]) node[part] = { __cases: [], __children: {} };
        node = node[part].__children;
      });
    });

    list.forEach((c) => {
      const gp = c.group_path;
      if (!gp) {
        noGroup.push(c);
        return;
      }
      const parts = gp.split('/').map((p) => p.trim()).filter(Boolean);
      let node = root;
      parts.forEach((part, idx) => {
        if (!node[part]) node[part] = { __cases: [], __children: {} };
        if (idx === parts.length - 1) {
          node[part].__cases.push(c);
        }
        node = node[part].__children;
      });
    });

    // 递归构建 Tree 节点
    function buildNodes(nodeMap: Record<string, any>, parentPath: string): GroupTreeNode[] {
      const nodes: GroupTreeNode[] = [];
      const entries = Object.entries(nodeMap).sort(([a], [b]) => a.localeCompare(b));
      for (const [name, val] of entries) {
        const fullPath = parentPath ? `${parentPath}/${name}` : name;
        const childNodes = buildNodes(val.__children || {}, fullPath);
        const caseCount = val.__cases?.length || 0;
        const totalCases = caseCount + countCasesInNodes(childNodes);
        nodes.push({
          title: (
            <Space>
              <FolderOutlined style={{ color: '#d97706' }} />
              <span style={{ fontWeight: 600 }}>{name}</span>
              <Badge count={totalCases} style={{ backgroundColor: '#e5e7eb', color: '#6b7280' }} />
            </Space>
          ),
          key: `group::${fullPath}`,
          children: [
            ...(val.__cases || []).map((c: TestCase) => caseNode(c)),
            ...childNodes,
          ],
        });
      }
      return nodes;
    }

    // 递归统计节点下所有用例数
    function countCasesInNodes(nodes: GroupTreeNode[]): number {
      let count = 0;
      nodes.forEach((n) => {
        if (n.caseData) count += 1;
        if (n.children) count += countCasesInNodes(n.children);
      });
      return count;
    }

    const result = buildNodes(root, '');
    // 添加未分组节点
    if (noGroup.length > 0) {
      result.push({
        title: (
          <Space>
            <FolderOutlined style={{ color: '#9ca3af' }} />
            <span style={{ fontWeight: 600 }}>未分组</span>
            <Badge count={noGroup.length} style={{ backgroundColor: '#e5e7eb', color: '#6b7280' }} />
          </Space>
        ),
        key: 'group::',
        children: noGroup.map((c) => caseNode(c)),
      });
    }
    return result;
  }

  const groupTreeData = buildGroupTree(
    filtered,
    apiGroups.map((item: any) => item.path)
  );

  // 批量执行弹窗：按分组选择接口（父级分组包含其下所有子分组）
  // 标签里带「已选/总数」，追加模式下能直观看出某个分组选了多少
  const batchGroupOptions = useMemo(() => {
    const options = buildGroupSelectOptions([
      ...filtered.map((item) => item.group_path || ''),
      ...apiGroups.map((item: any) => item.path),
    ]);
    const selectedSet = new Set(selectedRowKeys);
    return options.map((option) => {
      const groupItems = filtered.filter((item) =>
        matchesGroupPath(item.group_path, option.value)
      );
      const selectedCount = groupItems.filter((item) =>
        selectedSet.has(item.id)
      ).length;
      return {
        value: option.value,
        label: `${option.display}（${selectedCount}/${groupItems.length}）`,
      };
    });
  }, [filtered, apiGroups, selectedRowKeys]);

  /**
   * 弹窗里表格实际展示的接口.
   *
   * 选了模块就只列该模块（含子模块）下的接口，让「看到的」和「选中的」
   * 保持一致，避免在 319 条里翻找；清空模块选择后恢复展示全部筛选结果。
   * 已勾选的接口即使不在当前模块下也仍然保留在 selectedRowKeys 里，
   * 底部按钮的数量与提示都按真实选中数计算。
   */
  const batchVisibleCases = useMemo(() => {
    if (!batchViewGroupPath) return filtered;
    return filtered.filter((item) =>
      matchesGroupPath(item.group_path, batchViewGroupPath)
    );
  }, [filtered, batchViewGroupPath]);

  /**
   * 切换下方列表展示的模块（只影响可见范围，不改动已选）.
   *
   * 「看哪个模块」和「选中哪些接口」是两件事：用户可能想先收窄列表看清
   * 内容，再逐条勾选或点「全选本模块」。分组下拉与表格里的分组名都走这里。
   */
  function focusGroupPath(groupPath: string) {
    setBatchViewGroupPath(groupPath || undefined);
  }

  // 记录工作区实际宽度，用于限制目录最大宽度，避免把右侧详情挤没
  useEffect(() => {
    const element = workspaceRef.current;
    if (!element || typeof ResizeObserver === 'undefined') return;
    const observer = new ResizeObserver((entries) => {
      const width = entries[0]?.contentRect.width ?? element.clientWidth;
      if (width > 0) setWorkspaceWidth(width);
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, [viewMode, groupTreeData.length]);

  // 让左右两栏贴合当前视口高度，各自内部滚动，页面本身不随目录展开
  useEffect(() => {
    function updateWorkspaceHeight() {
      const element = workspaceRef.current;
      if (!element) return;
      if (window.innerWidth <= 767) {
        setWorkspaceHeight(undefined);
        return;
      }
      const top = element.getBoundingClientRect().top;
      setWorkspaceHeight(Math.max(280, Math.round(window.innerHeight - top - 76)));
    }

    updateWorkspaceHeight();
    window.addEventListener('resize', updateWorkspaceHeight);
    return () => window.removeEventListener('resize', updateWorkspaceHeight);
  }, [viewMode, cases.length, groupTreeData.length]);

  const sidebarMaxWidth =
    workspaceWidth > 0
      ? Math.max(
          SIDEBAR_MIN_WIDTH,
          Math.min(SIDEBAR_MAX_WIDTH, workspaceWidth - DETAIL_MIN_WIDTH)
        )
      : SIDEBAR_MAX_WIDTH;
  const effectiveSidebarWidth = clampSidebarWidth(sidebarWidth, sidebarMaxWidth);

  function resizeSidebarTo(nextWidth: number) {
    setSidebarWidth(clampSidebarWidth(nextWidth, sidebarMaxWidth));
  }

  function handleSidebarResizeStart(event: ReactPointerEvent<HTMLDivElement>) {
    if (event.button !== 0) return;
    event.preventDefault();
    stopSidebarResizeRef.current?.();
    setSidebarDragging(true);

    const startX = event.clientX;
    const startWidth = effectiveSidebarWidth;
    const previousCursor = document.body.style.cursor;
    const previousUserSelect = document.body.style.userSelect;
    document.body.style.cursor = 'col-resize';
    document.body.style.userSelect = 'none';

    const handleMove = (moveEvent: PointerEvent) => {
      setSidebarWidth(
        clampSidebarWidth(startWidth + moveEvent.clientX - startX, sidebarMaxWidth)
      );
    };
    const stop = () => {
      setSidebarDragging(false);
      document.body.style.cursor = previousCursor;
      document.body.style.userSelect = previousUserSelect;
      document.removeEventListener('pointermove', handleMove);
      document.removeEventListener('pointerup', stop);
      document.removeEventListener('pointercancel', stop);
      stopSidebarResizeRef.current = null;
    };

    document.addEventListener('pointermove', handleMove);
    document.addEventListener('pointerup', stop);
    document.addEventListener('pointercancel', stop);
    stopSidebarResizeRef.current = stop;
  }

  function handleSidebarResizeKeyDown(event: ReactKeyboardEvent<HTMLDivElement>) {
    const step = event.shiftKey ? 64 : 16;
    if (event.key === 'ArrowLeft') {
      event.preventDefault();
      resizeSidebarTo(effectiveSidebarWidth - step);
    } else if (event.key === 'ArrowRight') {
      event.preventDefault();
      resizeSidebarTo(effectiveSidebarWidth + step);
    } else if (event.key === 'Home') {
      event.preventDefault();
      resizeSidebarTo(SIDEBAR_MIN_WIDTH);
    } else if (event.key === 'End') {
      event.preventDefault();
      resizeSidebarTo(sidebarMaxWidth);
    }
  }

  // 组件卸载时如果仍在拖拽，清理监听和页面光标
  useEffect(
    () => () => {
      stopSidebarResizeRef.current?.();
    },
    []
  );

  // 右键菜单：移动到分组
  async function handleMoveGroup(sourcePath: string, targetPath: string) {
    // 找出该分组下的所有用例
    const casesToMove = cases.filter((c) => (c.group_path || '') === sourcePath);
    if (casesToMove.length === 0) {
      message.warning('该分组下没有接口');
      return;
    }
    setMovingGroup(true);
    try {
      // 逐个更新 group_path
      await Promise.all(
        casesToMove.map((c) =>
          testCaseApi.update(c.id, { group_path: targetPath || null })
        )
      );
      message.success(`已移动 ${casesToMove.length} 个接口到 "${targetPath || '未分组'}"`);
      setMoveGroupModalOpen(false);
      setMoveGroupTarget('');
      loadData();
    } catch (e: any) {
      message.error(e.message);
    } finally {
      setMovingGroup(false);
    }
  }

  // ---- 单个执行 ----
  async function handleQuickExecute(caseId: string, title?: string) {
    setExecutingId(caseId);
    try {
      const res = await executionApi.runSavedCase(caseId, selectedEnvironmentId || undefined);
      const status = res.data.status;
      setLastResults((prev) => ({ ...prev, [caseId]: status }));
      setSingleResult({
        visible: true,
        title: title || cases.find((c) => c.id === caseId)?.title || '执行结果',
        result: res.data,
      });
      await loadRecentResults();
      if (status === 'passed') message.success('执行通过');
      else if (status === 'failed') message.warning('断言未通过');
      else message.error('执行出错');
    } catch (e: any) {
      message.error(e.message);
    } finally {
      setExecutingId(null);
    }
  }

  // ---- 批量执行 ----
  async function handleBatchExecute() {
    if (selectedRowKeys.length === 0) {
      message.warning('请先勾选要执行的接口');
      return;
    }
    setBatchExecuting(true);
    try {
      const res = await testCaseApi.batchExecute(selectedRowKeys, selectedEnvironmentId || undefined);
      const d = res.data;
      setLastResults((prev) => {
        const next = { ...prev };
        d.results.forEach((r: any) => {
          if (r.case_id) next[r.case_id] = r.status;
        });
        return next;
      });
      setBatchResults({
        visible: true,
        total: d.total,
        passed: d.passed,
        failed: d.failed,
        error: d.error,
        results: d.results,
      });
      await loadRecentResults();
      message.success(`批量执行完成: ${d.passed} 通过, ${d.failed} 失败, ${d.error} 错误`);
      setBatchModalOpen(false);
    } catch (e: any) {
      message.error(e.message);
    } finally {
      setBatchExecuting(false);
    }
  }

  // ---- 查看批量执行单条详情 ----
  async function openBatchDetail(record: any) {
    if (!record?.history_id) {
      message.info('该接口未生成可查看的执行详情');
      return;
    }
    setBatchDetail({ title: record.title || '执行详情', loading: true, result: null });
    try {
      const res = await historyApi.get(record.history_id);
      setBatchDetail({
        title: record.title || '执行详情',
        loading: false,
        result: historyToExecutionResult(res.data),
      });
    } catch (e: any) {
      setBatchDetail(null);
      message.error(e.message);
    }
  }

  // ---- 批量删除 ----
  async function handleBatchDelete() {
    if (selectedRowKeys.length === 0) {
      message.warning('请先勾选要删除的接口');
      return;
    }
    try {
      const res = await testCaseApi.batchDelete(selectedRowKeys);
      message.success(`已删除 ${res.data.deleted} 个接口`);
      setSelectedRowKeys([]);
      loadData();
    } catch (e: any) {
      message.error(e.message);
    }
  }

  // ---- 批量移动 ----
  async function handleBatchMove() {
    if (selectedRowKeys.length === 0) {
      message.warning('请先勾选要移动的接口');
      return;
    }
    setMoveTargetId('');
    setMoveCaseGroupTarget('');
    setMoveGroupPaths([]);
    setMoveModalOpen(true);
  }

  function closeMoveModal() {
    setMoveModalOpen(false);
    setMoveTargetId('');
    setMoveCaseGroupTarget('');
    setMoveGroupPaths([]);
  }

  async function confirmMove() {
    if (!moveTargetId) {
      message.warning('请选择目标项目');
      return;
    }
    setMoving(true);
    try {
      const targetId = moveTargetId === '__none__' ? null : moveTargetId;
      const targetGroup = targetId ? moveCaseGroupTarget || null : null;
      const res = await testCaseApi.batchMove(
        selectedRowKeys,
        targetId as string | null,
        targetGroup
      );
      message.success(`已移动 ${res.data.moved} 个接口`);
      closeMoveModal();
      setSelectedRowKeys([]);
      loadData();
    } catch (e: any) {
      message.error(e.message);
    } finally {
      setMoving(false);
    }
  }

  // ---- 单个复制 ----
  async function handleCopy(caseId: string) {
    try {
      const res = await testCaseApi.copy(caseId);
      message.success('复制成功');
      await loadData();
      if (res.data) {
        selectCase(res.data);
      }
    } catch (e: any) {
      message.error(e.message);
    }
  }

  // ---- 单个删除 ----
  async function handleDelete(caseId: string) {
    try {
      await testCaseApi.delete(caseId);
      message.success('删除成功');
      if (selectedCaseId === caseId) {
        setSelectedCaseId('');
        setSelectedTreeKey('');
      }
      await loadData();
    } catch (e: any) {
      message.error(e.message);
    }
  }

  // ---- 新建项目 ----
  async function handleCreateProject() {
    try {
      const values = await projectForm.validateFields();
      setCreatingProject(true);
      const res = await projectApi.create(values);
      message.success('项目创建成功');
      setProjectModalOpen(false);
      projectForm.resetFields();
      await loadProjects();
      setWorkspaceProjectId(res.data.id);
    } catch (e: any) {
      if (e.errorFields) return;
      message.error(e.message);
    } finally {
      setCreatingProject(false);
    }
  }

  function openCreateCase() {
    setEditingCase(null);
    setCaseFiles([]);
    caseForm.resetFields();
    caseForm.setFieldsValue({
      method: 'GET',
      project_id: selectedProjectId || undefined,
      timeout: DEFAULT_CASE_TIMEOUT_SECONDS,
      retry_count: 0,
      retry_interval: 1,
      assertions: [
        { assertion_type: 'status_code', expression: '', operator: 'eq', expected_text: '200', priority: 'P0', order: 0 },
      ],
    });
    setCaseModalOpen(true);
  }

  function openEditCase(record: TestCase) {
    setEditingCase(record);
    setCaseFiles(
      (record.files || []).map((file: any) => ({
        field: file.field || file.name || 'file',
        filename: file.filename || 'file',
        content_type: file.content_type || 'application/octet-stream',
        size: Number(file.size || 0),
        content_base64: file.content_base64 || '',
        content: file.content,
      })),
    );
    const existing = record.assertions || [];
    caseForm.setFieldsValue({
      title: record.title,
      method: record.method,
      url: record.url,
      group_path: record.group_path || '',
      project_id: record.project_id,
      headers: formatJson(record.headers),
      params: formatJson(record.params),
      body: formatBodyForForm(record.body),
      timeout: record.timeout ?? DEFAULT_CASE_TIMEOUT_SECONDS,
      retry_count: record.retry_count ?? 0,
      retry_interval: record.retry_interval ?? 1,
      assertions: existing.length
        ? existing.map((rule, index) => assertionToFormValue(rule, index))
        : [
            { assertion_type: 'status_code', expression: '', operator: 'eq', expected_text: '200', priority: 'P1', order: 0 },
          ],
    });
    setCaseModalOpen(true);
  }

  async function addCaseFiles(fileList: FileList | null) {
    if (!fileList?.length) return;
    const added: CaseFileItem[] = [];
    for (const file of Array.from(fileList)) {
      if (file.size > MAX_CASE_FILE_BYTES) {
        message.error(`${file.name} 超过 10 MB，未添加`);
        continue;
      }
      try {
        added.push({
          field: 'file',
          filename: file.name,
          content_type: file.type || 'application/octet-stream',
          size: file.size,
          content_base64: await readFileAsBase64(file),
        });
      } catch {
        message.error(`${file.name} 读取失败`);
      }
    }
    if (added.length) setCaseFiles((prev) => [...prev, ...added]);
  }

  function updateCaseFileField(index: number, field: string) {
    setCaseFiles((prev) =>
      prev.map((item, itemIndex) => (itemIndex === index ? { ...item, field } : item)),
    );
  }

  function removeCaseFile(index: number) {
    setCaseFiles((prev) => prev.filter((_, itemIndex) => itemIndex !== index));
  }

  // ---- 新建/编辑用例 ----
  async function handleSaveCase() {
    try {
      const values = await caseForm.validateFields();
      setCreatingCase(true);
      const requestDefinition = {
        title: values.title,
        method: values.method,
        url: values.url,
        headers: parseJsonText(values.headers, 'Headers', {
          expectedType: 'object',
        }) as Record<string, string>,
        params: parseJsonText(values.params, 'Query Params', {
          expectedType: 'object',
        }) as Record<string, unknown>,
        timeout: Number(values.timeout) || DEFAULT_CASE_TIMEOUT_SECONDS,
        retry_count: Number(values.retry_count) || 0,
        retry_interval: Number(values.retry_interval) || 0,
      };
      const assertions = assertionsFromFormValues(values.assertions);
      let res;
      if (editingCase) {
        const updatePayload: TestCaseUpdate = {
          ...requestDefinition,
          body: caseRawBody
            ? values.body || null
            : values.body?.trim()
              ? parseJsonText(values.body, 'Body')
              : null,
          group_path: values.group_path || null,
          project_id: values.project_id ?? null,
          files: caseFiles,
          assertions,
        };
        res = await testCaseApi.update(editingCase.id, updatePayload);
      } else {
        const createPayload: TestCaseCreate = {
          ...requestDefinition,
          body: caseRawBody
            ? values.body || undefined
            : values.body?.trim()
              ? parseJsonText(values.body, 'Body')
              : undefined,
          group_path: values.group_path || '',
          project_id: values.project_id || selectedProjectId || undefined,
          files: caseFiles,
          markers: [],
          assertions: assertions.length
            ? assertions
            : [
                {
                  assertion_type: 'status_code',
                  operator: 'eq',
                  expected: '200',
                  priority: 'P0',
                  order: 0,
                },
              ],
        };
        res = await testCaseApi.create(createPayload);
      }
      message.success(editingCase ? '接口更新成功' : '用例创建成功');
      setCaseModalOpen(false);
      setEditingCase(null);
      caseForm.resetFields();
      await loadData();
      if (res.data) {
        selectCase(res.data);
      }
    } catch (e: any) {
      if (e.errorFields) return;
      message.error(e.message);
    } finally {
      setCreatingCase(false);
    }
  }

  // ---- 变更历史 ----
  async function openChangeLog(caseId: string) {
    setChangeLogOpen(true);
    setChangeLogLoading(true);
    setChangeLogs([]);
    try {
      const res = await changeLogApi.getByCaseId(caseId);
      setChangeLogs(res.data || []);
    } catch (e: any) {
      message.error(e.message);
    } finally {
      setChangeLogLoading(false);
    }
  }

  /** 打开某条接口用例的执行历史（每次调用的时间/状态/耗时） */
  async function openExecHistory(caseId: string, caseTitle: string) {
    setExecHistoryOpen(true);
    setExecHistoryLoading(true);
    setExecHistoryCaseTitle(caseTitle);
    setExecHistoryRows([]);
    setExecHistoryDetail(null);
    try {
      const res = await historyApi.list({
        page: 1,
        page_size: 100,
        test_case_id: caseId,
      });
      setExecHistoryRows(res.data || []);
    } catch (e: any) {
      message.error(e.message);
    } finally {
      setExecHistoryLoading(false);
    }
  }

  /**
   * 加载某次执行的完整详情（响应体、断言结果等）.
   *
   * 列表接口只返回摘要（避免几十 MB 的大字段），所以点开某一行时
   * 再按记录 ID 单独取一次完整内容。
   */
  async function openExecHistoryDetail(recordId: string) {
    setExecHistoryDetailLoading(true);
    try {
      const res = await historyApi.get(recordId);
      setExecHistoryDetail(res.data || null);
    } catch (e: any) {
      message.error(e.message);
    } finally {
      setExecHistoryDetailLoading(false);
    }
  }

  // ---- 下载接口文档 ----
  async function handleDownloadDoc(caseId: string) {
    try {
      await testCaseApi.downloadDoc(caseId);
    } catch (e: any) {
      message.error(e.message);
    }
  }

  function openDebugger(record: TestCase) {
    navigate(`/quick-test?case_id=${encodeURIComponent(record.id)}`);
  }

  const renderActions = (c: TestCase) => (
    <Space size={2}>
      <Tooltip title="打开调试">
        <Button
          size="small"
          type="text"
          icon={<ThunderboltOutlined />}
          onClick={(e) => {
            e.stopPropagation();
            openDebugger(c);
          }}
        />
      </Tooltip>
      <Tooltip title="执行">
        <Button
          size="small"
          type="text"
          icon={<PlayCircleOutlined />}
          loading={executingId === c.id}
          onClick={(e) => {
            e.stopPropagation();
            handleQuickExecute(c.id, c.title);
          }}
        />
      </Tooltip>
      <Tooltip title="编辑">
        <Button
          size="small"
          type="text"
          icon={<EditOutlined />}
          onClick={(e) => {
            e.stopPropagation();
            openEditCase(c);
          }}
        />
      </Tooltip>
      <Tooltip title="复制">
        <Button
          size="small"
          type="text"
          icon={<CopyOutlined />}
          onClick={(e) => {
            e.stopPropagation();
            handleCopy(c.id);
          }}
        />
      </Tooltip>
      <Tooltip title="修改历史">
        <Button
          size="small"
          type="text"
          icon={<HistoryOutlined />}
          onClick={(e) => {
            e.stopPropagation();
            openChangeLog(c.id);
          }}
        />
      </Tooltip>
      <Dropdown
        trigger={['click']}
        menu={{
          items: [
            {
              key: 'download',
              icon: <DownloadOutlined />,
              label: '下载文档',
              onClick: () => void handleDownloadDoc(c.id),
            },
            {
              key: 'delete',
              icon: <DeleteOutlined />,
              label: '删除',
              danger: true,
              onClick: () => {
                Modal.confirm({
                  title: '确认删除该接口？',
                  content: c.title,
                  okText: '删除',
                  okButtonProps: { danger: true },
                  cancelText: '取消',
                  onOk: () => handleDelete(c.id),
                });
              },
            },
          ],
        }}
      >
        <Tooltip title="更多">
          <Button
            size="small"
            type="text"
            icon={<MoreOutlined />}
            onClick={(e) => e.stopPropagation()}
          />
        </Tooltip>
      </Dropdown>
    </Space>
  );

  // 批量操作工具栏
  const batchToolbar = selectedRowKeys.length > 0 && (
    <div
      style={{
        display: 'flex',
        alignItems: 'center',
        gap: 12,
        padding: '8px 12px',
        background: '#f8fafc',
        border: '1px solid #dbeafe',
        borderRadius: 6,
        marginBottom: 12,
      }}
    >
      <span style={{ fontWeight: 600, color: '#1e40af' }}>
        已选中 {selectedRowKeys.length} 个接口
      </span>
      <Button
        type="primary"
        icon={<ThunderboltOutlined />}
        loading={batchExecuting}
        onClick={handleBatchExecute}
      >
        批量执行
      </Button>
      <Button icon={<DragOutlined />} onClick={handleBatchMove}>
        移动到项目
      </Button>
      <Popconfirm
        title={`确认删除选中的 ${selectedRowKeys.length} 个接口？`}
        onConfirm={handleBatchDelete}
      >
        <Button danger icon={<DeleteOutlined />}>
          批量删除
        </Button>
      </Popconfirm>
      <Button type="link" onClick={() => setSelectedRowKeys([])}>
        取消选择
      </Button>
    </div>
  );

  const selectedRecentResult = selectedCase
    ? recentResults[selectedCase.id]
    : undefined;
  const selectedExecutionStatus = selectedCase
    ? lastResults[selectedCase.id] || selectedRecentResult?.status
    : undefined;

  function renderDataSection(title: string, value: unknown, emptyText: string) {
    return (
      <section className="api-detail-section">
        <div className="api-detail-section-title">{title}</div>
        {hasContent(value) ? (
          <pre className="api-json-preview">{typeof value === 'string' ? value : formatJson(value)}</pre>
        ) : (
          <div className="api-detail-empty">{emptyText}</div>
        )}
      </section>
    );
  }

  return (
    <div className="api-list-page">
      <Card
        title={
          <Space>
            <ApiOutlined />
            <span>API 接口</span>
            <span style={{ color: '#6b7280', fontSize: 13, fontWeight: 400 }}>
              共 {cases.length} 个接口
            </span>
          </Space>
        }
        extra={
          <Space>
            <Button icon={<PlusOutlined />} onClick={() => setProjectModalOpen(true)}>
              新建项目
            </Button>
            <Button onClick={() => navigate('/import')}>导入</Button>
            <Button
              icon={<ThunderboltOutlined />}
              disabled={filtered.length === 0}
              onClick={() => setBatchModalOpen(true)}
            >
              批量执行
            </Button>
            <Button
              type="primary"
              icon={<PlusOutlined />}
              onClick={openCreateCase}
            >
              新建用例
            </Button>
          </Space>
        }
      >
        <div
          style={{
            display: 'flex',
            justifyContent: 'space-between',
            marginBottom: 16,
            flexWrap: 'wrap',
            gap: 12,
          }}
        >
          <Space wrap>
            <Select
              value={selectedProjectId}
              onChange={handleProjectChange}
              style={{ width: 210 }}
              placeholder="全部项目"
              showSearch
              optionFilterProp="label"
              options={[
                { value: '', label: '全部项目' },
                ...projects.map((p) => ({ value: p.id, label: p.name })),
              ]}
            />
            <Select
              value={methodFilter}
              onChange={setMethodFilter}
              style={{ width: 130 }}
              suffixIcon={<FilterOutlined />}
              options={[
                { value: '', label: '全部方法' },
                ...METHODS.map((method) => ({ value: method, label: method })),
              ]}
            />
            <Select
              value={groupFilter}
              onChange={(value) => {
                setGroupFilter(value);
                // 同步侧栏目录树的选中态与标题，避免两处显示不一致
                if (value) {
                  setSelectedGroupPath(value);
                  setSelectedTreeKey(`group::${value}`);
                } else {
                  setSelectedGroupPath('');
                  setSelectedTreeKey('');
                }
              }}
              style={{ width: 180 }}
              suffixIcon={<FilterOutlined />}
              popupMatchSelectWidth={420}
              labelRender={({ value }) => {
                const path = String(value ?? '');
                return path ? (
                  <span title={path}>{splitGroupPath(path).leaf}</span>
                ) : (
                  <span>全部分组</span>
                );
              }}
              optionRender={(option) => {
                const path = String(option.value ?? '');
                if (!path) return <span>全部分组</span>;
                const { leaf, prefix } = splitGroupPath(path);
                return (
                  <div className="api-group-option" title={path}>
                    <span className="api-group-option-leaf">{leaf}</span>
                    {prefix && <span className="api-group-option-path">{prefix}</span>}
                  </div>
                );
              }}
              options={[
                { value: '', label: '全部分组' },
                ...groupOptions.map((group) => ({ value: group, label: group })),
              ]}
            />
            <Select
              mode="multiple"
              value={statusFilter}
              onChange={setStatusFilter}
              allowClear
              placeholder="全部状态"
              maxTagCount={2}
              style={{ width: 210 }}
              suffixIcon={<FilterOutlined />}
              data-testid="status-filter"
              options={[
                {
                  value: 'passed',
                  label: `通过 (${statusCounts.passed ?? 0})`,
                },
                {
                  value: 'failed',
                  label: `失败 (${statusCounts.failed ?? 0})`,
                },
                {
                  value: 'error',
                  label: `错误 (${statusCounts.error ?? 0})`,
                },
                {
                  value: 'skipped',
                  label: `跳过 (${statusCounts.skipped ?? 0})`,
                },
                {
                  value: 'none',
                  label: `未执行 (${statusCounts.none ?? 0})`,
                },
              ]}
              // 用颜色圆点对应目录树的着色，避免只靠文字分辨
              labelRender={({ value }) => {
                const info = describeStatusFilterValue(String(value ?? ''));
                return (
                  <Space size={6}>
                    <Badge color={info.color} />
                    <span>{info.label}</span>
                  </Space>
                );
              }}
              optionRender={(option) => {
                const value = String(option.value ?? '');
                const info = describeStatusFilterValue(value);
                return (
                  <Space size={6}>
                    <Badge color={info.color} />
                    <span>{info.label}</span>
                    <span style={{ color: '#9ca3af', fontSize: 12 }}>
                      {statusCounts[value] ?? 0}
                    </span>
                  </Space>
                );
              }}
            />
            <Input
              placeholder="搜索名称、URL、分组"
              allowClear
              style={{ width: 260 }}
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              prefix={<SearchOutlined />}
            />
          </Space>
          <Space wrap>
            <Segmented
              value={viewMode}
              onChange={(v) => setViewMode(v as 'table' | 'tree')}
              options={[
                { label: '列表', value: 'table' },
                { label: '工作台', value: 'tree' },
              ]}
            />
            <Button icon={<ReloadOutlined />} onClick={loadData}>刷新</Button>
            <Button icon={<FolderOutlined />} onClick={() => openCreateGroup()}>
              新建分组
            </Button>
          </Space>
        </div>

        <div
          style={{
            display: 'flex',
            gap: 8,
            alignItems: 'center',
            flexWrap: 'wrap',
            marginBottom: 12,
            minHeight: 24,
          }}
        >
          <span style={{ color: '#6b7280', fontSize: 13 }}>
            当前显示 {filtered.length} 个
          </span>
          {METHODS.map((method) => {
            const count = filtered.filter((item) => item.method === method).length;
            return count > 0 ? (
              <Tag key={method} color={methodColor[method]}>
                {method} {count}
              </Tag>
            ) : null;
          })}
        </div>

        {batchToolbar}

        {viewMode === 'table' && (
          filtered.length === 0 ? (
            <Empty description="暂无接口，请新建或导入接口" style={{ padding: 40 }}>
              <Space>
                <Button type="primary" onClick={openCreateCase}>
                  新建用例
                </Button>
                <Button onClick={() => navigate('/import')}>导入接口</Button>
              </Space>
            </Empty>
          ) : (
            <Table
              dataSource={filtered}
              rowKey="id"
              loading={loading}
              size="middle"
              rowSelection={{
                selectedRowKeys,
                onChange: (keys) => setSelectedRowKeys(keys as string[]),
              }}
              onRow={(record) => ({
                onClick: () => selectCase(record),
              })}
              pagination={{ pageSize: 20, showTotal: (t) => `共 ${t} 条` }}
              columns={[
                {
                  title: '方法',
                  dataIndex: 'method',
                  width: 78,
                  render: (method: string) => (
                    <Tag color={methodColor[method] || 'default'}>{method}</Tag>
                  ),
                },
                {
                  title: '接口',
                  dataIndex: 'title',
                  ellipsis: true,
                  render: (title: string, record) => (
                    <div style={{ minWidth: 0 }}>
                      <div style={{ fontWeight: 600 }}>{title}</div>
                      <div
                        style={{
                          color: '#6b7280',
                          fontFamily: 'monospace',
                          fontSize: 12,
                          overflow: 'hidden',
                          textOverflow: 'ellipsis',
                          whiteSpace: 'nowrap',
                        }}
                      >
                        {record.url}
                      </div>
                    </div>
                  ),
                },
                {
                  title: '分组',
                  dataIndex: 'group_path',
                  width: 150,
                  ellipsis: true,
                  render: (value: string) => value || <span style={{ color: '#9ca3af' }}>未分组</span>,
                },
                {
                  title: '项目',
                  dataIndex: 'project_id',
                  width: 150,
                  ellipsis: true,
                  render: (projectId: string) =>
                    projectId ? projectNameMap.get(projectId)?.name || projectId : '未分类',
                },
                {
                  title: '标记',
                  dataIndex: 'markers',
                  width: 150,
                  render: (markers: string[]) =>
                    (markers || []).slice(0, 2).map((marker) => (
                      <Tag key={marker}>{marker}</Tag>
                    )),
                },
                {
                  title: '最近执行',
                  width: 100,
                  render: (_, record) => {
                    // 与目录树同口径：手动颜色覆盖执行结果
                    const status = resolveCaseStatus(
                      record.color_tag,
                      lastResults[record.id] || recentResults[record.id]?.status
                    );
                    return status ? (
                      <Badge
                        color={statusBadge[status] || '#d9d9d9'}
                        text={statusLabel[status] || status}
                      />
                    ) : <span style={{ color: '#9ca3af' }}>未执行</span>;
                  },
                },
                {
                  title: '操作',
                  width: 210,
                  align: 'right',
                  render: (_, record) => renderActions(record),
                },
              ]}
            />
          )
        )}

        {viewMode === 'tree' && (
          groupTreeData.length === 0 ? (
            <Empty description="暂无接口，请新建或导入接口" style={{ padding: 40 }}>
              <Space>
                <Button type="primary" onClick={openCreateCase}>
                  新建用例
                </Button>
                <Button onClick={() => navigate('/import')}>导入接口</Button>
              </Space>
            </Empty>
          ) : (
            <div
              ref={workspaceRef}
              className={`api-workspace${sidebarDragging ? ' api-workspace--resizing' : ''}`}
              style={{
                '--api-sidebar-width': `${effectiveSidebarWidth}px`,
                height: workspaceHeight ? `${workspaceHeight}px` : undefined,
              } as CSSProperties}
            >
              <aside id="api-asset-sidebar" className="api-workspace-sidebar">
                <div className="api-workspace-sidebar-header">
                  <div>
                    <div className="api-workspace-sidebar-title">
                      <FolderOutlined />
                      <span>接口资产</span>
                    </div>
                    <div className="api-workspace-sidebar-caption">
                      {selectedGroupPath || '全部分组'} · {filtered.length} 个接口
                    </div>
                  </div>
                  <Tooltip title="右键分组可批量移动">
                    <Button type="text" size="small" icon={<MoreOutlined />} />
                  </Tooltip>
                </div>
                <Tree
                  className="api-asset-tree"
                  treeData={groupTreeData}
                  showLine
                  blockNode
                  selectedKeys={[
                    selectedTreeKey || selectedCase?.id || '',
                  ].filter(Boolean)}
                  onSelect={(keys) => {
                    const key = String(keys[0] || '');
                    if (!key) return;
                    if (key.startsWith('group::')) {
                      selectGroup(key.replace('group::', ''));
                      return;
                    }
                    const record = filtered.find((item) => item.id === key);
                    if (record) selectCase(record);
                  }}
                  titleRender={(node) => {
                    if (
                      typeof node.key === 'string' &&
                      node.key.startsWith('group::') &&
                      !node.caseData
                    ) {
                      const groupPath = node.key.replace('group::', '');
                      return (
                        <Dropdown
                          trigger={['contextMenu']}
                          menu={{
                            items: [
                              {
                                key: 'edit',
                                label: '编辑分组',
                                icon: <EditOutlined />,
                                onClick: () =>
                                  openEditGroup(
                                    apiGroups.find((g: any) => g.path === groupPath) || {
                                      id: `derived::${groupPath}`,
                                      path: groupPath,
                                      name: groupPath.split('/').pop(),
                                      parent_path: groupPath.includes('/')
                                        ? groupPath.split('/').slice(0, -1).join('/')
                                        : null,
                                      derived: true,
                                    }
                                  ),
                              },
                              {
                                key: 'create-child',
                                label: '新建子分组',
                                icon: <PlusOutlined />,
                                onClick: () => openCreateGroup(groupPath),
                              },
                              {
                                key: 'move',
                                label: '将接口移动到其他分组...',
                                onClick: () => {
                                  setMoveGroupSource(groupPath);
                                  setMoveGroupTarget('');
                                  setMoveGroupModalOpen(true);
                                },
                              },
                              {
                                key: 'select',
                                label: '查看此分组',
                                onClick: () => selectGroup(groupPath),
                              },
                              {
                                key: 'delete',
                                label: '删除分组',
                                icon: <DeleteOutlined />,
                                danger: true,
                                onClick: () => {
                                  const target = apiGroups.find((g: any) => g.path === groupPath);
                                  if (!target || String(target.id).startsWith('derived::')) {
                                    message.info('该分组由接口分组路径决定，请先删除或移动其中接口');
                                    return;
                                  }
                                  Modal.confirm({
                                    title: `确认删除分组「${groupPath}」？`,
                                    content: '其下接口与子分组会移动到上级分组。',
                                    okButtonProps: { danger: true },
                                    onOk: () => handleDeleteGroup(target),
                                  });
                                },
                              },
                            ],
                          }}
                        >
                          <span className="api-tree-folder">{node.title}</span>
                        </Dropdown>
                      );
                    }
                    if (node.caseData) {
                      const record = node.caseData;
                      const autoStatus =
                        lastResults[record.id] ||
                        recentResults[record.id]?.status;
                      // 颜色即状态：手动设置的颜色直接覆盖执行结果，
                      // 二者共用 is-<status> 类名，筛选与着色口径一致
                      const status = resolveCaseStatus(
                        record.color_tag,
                        autoStatus
                      );
                      const className = `api-tree-case${
                        status ? ` is-${status}` : ''
                      }`;
                      const statusText = record.color_tag
                        ? `手动设为：${
                            MANUAL_COLORS.find(
                              (c) => c.key === record.color_tag
                            )?.label || record.color_tag
                          }${
                            autoStatus
                              ? `（最近执行：${
                                  statusLabel[autoStatus] || autoStatus
                                }）`
                              : ''
                          }`
                        : status
                          ? `最近执行：${statusLabel[status] || status}`
                          : '尚未执行';
                      return (
                        <Dropdown
                          trigger={['contextMenu']}
                          menu={{
                            items: [
                              {
                                key: 'manual-title',
                                label: '设置颜色（即状态）',
                                disabled: true,
                              },
                              ...MANUAL_COLORS.map((item) => ({
                                key: `color::${item.key}`,
                                label: (
                                  <Space size={6}>
                                    <Badge color={item.color} />
                                    <span>{item.label}</span>
                                  </Space>
                                ),
                                onClick: () =>
                                  handleSetColorTag(record, item.key),
                              })),
                              { type: 'divider' as const },
                              {
                                key: 'color::',
                                label: '清除颜色（恢复按执行结果）',
                                onClick: () => handleSetColorTag(record, ''),
                              },
                            ],
                          }}
                        >
                          <div
                            className={className}
                            title={`${record.title}\n${record.url}\n${statusText}\n右键可设置颜色/状态`}
                          >
                            <Tag
                              color={methodColor[record.method] || 'default'}
                              className="api-tree-method"
                            >
                              {record.method}
                            </Tag>
                            <span className="api-tree-case-name">
                              {record.title}
                            </span>
                            {status && (
                              <Badge
                                color={statusBadge[status] || '#d9d9d9'}
                                className="api-tree-status"
                              />
                            )}
                          </div>
                        </Dropdown>
                      );
                    }
                    return node.title;
                  }}
                />
              </aside>

              <Tooltip title="拖动调整目录宽度，双击恢复默认">
                <div
                  className={`api-workspace-resizer${sidebarDragging ? ' is-dragging' : ''}`}
                  role="separator"
                  aria-label="调整接口目录宽度"
                  aria-orientation="vertical"
                  aria-controls="api-asset-sidebar"
                  aria-valuemin={SIDEBAR_MIN_WIDTH}
                  aria-valuemax={Math.round(sidebarMaxWidth)}
                  aria-valuenow={Math.round(effectiveSidebarWidth)}
                  tabIndex={0}
                  onPointerDown={handleSidebarResizeStart}
                  onDoubleClick={() => resizeSidebarTo(SIDEBAR_DEFAULT_WIDTH)}
                  onKeyDown={handleSidebarResizeKeyDown}
                />
              </Tooltip>

              <main className="api-workspace-detail">
                {selectedCase ? (
                  <>
                    <div className="api-detail-header">
                      <div className="api-detail-heading">
                        <div className="api-detail-context">
                          {projectNameMap.get(selectedCase.project_id || '')?.name ||
                            '未分类项目'}
                          <span>/</span>
                          {selectedCase.group_path || '未分组'}
                        </div>
                        <h2>{selectedCase.title}</h2>
                        <div className="api-detail-endpoint">
                          <Tag
                            color={methodColor[selectedCase.method] || 'default'}
                            className="api-detail-method"
                          >
                            {selectedCase.method}
                          </Tag>
                          <code>{selectedCase.url}</code>
                        </div>
                      </div>
                      <Space wrap className="api-detail-actions">
                        <Button
                          type="primary"
                          icon={<ThunderboltOutlined />}
                          onClick={() => openDebugger(selectedCase)}
                        >
                          调试
                        </Button>
                        <Button
                          icon={<PlayCircleOutlined />}
                          loading={executingId === selectedCase.id}
                          onClick={() => handleQuickExecute(selectedCase.id, selectedCase.title)}
                        >
                          执行
                        </Button>
                        <Button
                          icon={<EditOutlined />}
                          onClick={() => openEditCase(selectedCase)}
                        >
                          编辑
                        </Button>
                        <Button
                          icon={<CopyOutlined />}
                          onClick={() => handleCopy(selectedCase.id)}
                        >
                          复制
                        </Button>
                        <Button
                          icon={<HistoryOutlined />}
                          onClick={() => openChangeLog(selectedCase.id)}
                        >
                          历史
                        </Button>
                        <Tooltip title="查看这条接口的历次执行记录">
                          <Button
                            icon={<HistoryOutlined />}
                            onClick={() =>
                              void openExecHistory(
                                selectedCase.id,
                                selectedCase.title
                              )
                            }
                          >
                            执行历史
                          </Button>
                        </Tooltip>
                        <Dropdown
                          menu={{
                            items: [
                              {
                                key: 'download',
                                icon: <DownloadOutlined />,
                                label: '下载接口文档',
                                onClick: () =>
                                  void handleDownloadDoc(selectedCase.id),
                              },
                              {
                                key: 'delete',
                                icon: <DeleteOutlined />,
                                label: '删除接口',
                                danger: true,
                                onClick: () => {
                                  Modal.confirm({
                                    title: '确认删除该接口？',
                                    content: selectedCase.title,
                                    okText: '删除',
                                    okButtonProps: { danger: true },
                                    cancelText: '取消',
                                    onOk: () => handleDelete(selectedCase.id),
                                  });
                                },
                              },
                            ],
                          }}
                        >
                          <Button icon={<MoreOutlined />} aria-label="更多操作" />
                        </Dropdown>
                      </Space>
                    </div>

                    <div className="api-execution-strip">
                      <div>
                        <span className="api-execution-label">最近执行</span>
                        {selectedExecutionStatus ? (
                          <Badge
                            color={
                              statusBadge[selectedExecutionStatus] || '#d9d9d9'
                            }
                            text={
                              statusLabel[selectedExecutionStatus] ||
                              selectedExecutionStatus
                            }
                          />
                        ) : (
                          <span className="api-detail-empty">尚未执行</span>
                        )}
                      </div>
                      <div>
                        <span className="api-execution-label">HTTP 状态</span>
                        <strong>
                          {selectedRecentResult?.status_code ?? '--'}
                        </strong>
                      </div>
                      <div>
                        <span className="api-execution-label">耗时</span>
                        <strong>
                          {selectedRecentResult
                            ? `${Math.round(selectedRecentResult.duration * 1000)} ms`
                            : '--'}
                        </strong>
                      </div>
                      <div>
                        <span className="api-execution-label">执行时间</span>
                        <strong>
                          {selectedRecentResult?.executed_at
                            ? new Date(
                                selectedRecentResult.executed_at
                              ).toLocaleString('zh-CN')
                            : '--'}
                        </strong>
                      </div>
                    </div>

                    <div className="api-detail-meta">
                      <div>
                        <span>状态</span>
                        <Tag color={selectedCase.is_active ? 'green' : 'default'}>
                          {selectedCase.is_active ? '启用' : '停用'}
                        </Tag>
                      </div>
                      <div>
                        <span>断言</span>
                        <strong>{selectedCase.assertions?.length || 0} 条</strong>
                      </div>
                      <div>
                        <span>重试</span>
                        <strong>{selectedCase.retry_count || 0} 次</strong>
                      </div>
                      <div>
                        <span>更新时间</span>
                        <strong>
                          {selectedCase.updated_at
                            ? new Date(selectedCase.updated_at).toLocaleString(
                                'zh-CN'
                              )
                            : '--'}
                        </strong>
                      </div>
                    </div>

                    {selectedCase.description && (
                      <section className="api-detail-section">
                        <div className="api-detail-section-title">说明</div>
                        <div className="api-detail-description">
                          {selectedCase.description}
                        </div>
                      </section>
                    )}

                    <Divider />
                    <div className="api-payload-grid">
                      {renderDataSection(
                        '请求头',
                        selectedCase.headers,
                        '未配置请求头'
                      )}
                      {renderDataSection(
                        '查询参数',
                        selectedCase.params,
                        '未配置查询参数'
                      )}
                      {renderDataSection(
                        '请求体',
                        selectedCase.body,
                        '当前请求没有请求体'
                      )}
                      {renderDataSection(
                        '提取规则',
                        selectedCase.extract_rules,
                        '未配置变量提取'
                      )}
                    </div>
                  </>
                ) : (
                  <Empty
                    description="从左侧选择一个接口查看详情"
                    className="api-workspace-empty"
                  />
                )}
              </main>
            </div>
          )
        )}
      </Card>

      {/* 新建项目 Modal */}
      <Modal
        title="新建项目"
        open={projectModalOpen}
        onOk={handleCreateProject}
        confirmLoading={creatingProject}
        onCancel={() => setProjectModalOpen(false)}
        destroyOnHidden
      >
        <Form form={projectForm} layout="vertical">
          <Form.Item
            name="name"
            label="项目名称"
            rules={[{ required: true, message: '请输入项目名称' }]}
          >
            <Input placeholder="如：用户中心" />
          </Form.Item>
          <Form.Item name="code" label="项目标识">
            <Input placeholder="如：user-center（可选）" />
          </Form.Item>
          <Form.Item name="base_url" label="Base URL">
            <Input placeholder="如：http://robin.ep.local:30080" />
          </Form.Item>
          <Form.Item name="description" label="项目描述">
            <Input.TextArea rows={3} placeholder="项目描述（可选）" />
          </Form.Item>
        </Form>
      </Modal>

      {/* 新建/编辑用例 Modal */}
      <Modal
        title={editingCase ? '编辑接口' : '新建测试用例'}
        open={caseModalOpen}
        onOk={handleSaveCase}
        confirmLoading={creatingCase}
        onCancel={() => {
          setCaseModalOpen(false);
          setEditingCase(null);
        }}
        width={760}
        destroyOnHidden
        styles={{ body: { maxHeight: 'calc(100vh - 180px)', overflowY: 'auto' } }}
      >
        <Form form={caseForm} layout="vertical" initialValues={{ method: 'GET' }}>
          <Form.Item
            name="title"
            label="用例标题"
            rules={[{ required: true, message: '请输入用例标题' }]}
          >
            <Input placeholder="如：获取用户列表" />
          </Form.Item>
          <Row gutter={12}>
            <Col xs={24} sm={6}>
              <Form.Item name="method" label="请求方法" rules={[{ required: true }]}>
                <Select options={METHODS.map((m) => ({ label: m, value: m }))} />
              </Form.Item>
            </Col>
            <Col xs={24} sm={18}>
              <Form.Item
                name="url"
                label="请求 URL"
                rules={[{ required: true, message: '请输入请求 URL' }]}
              >
                <Input placeholder="http://api.example.com/users" />
              </Form.Item>
            </Col>
          </Row>
          <Form.Item name="group_path" label="分组路径">
            <Input placeholder="如：用户管理（可选）" />
          </Form.Item>
          <Row gutter={12}>
            <Col xs={24} sm={12}>
              <Form.Item
                name="timeout"
                label="请求超时（秒）"
                extra="慢接口（如触发远端刷新/推送）可调大；默认 300 秒"
                rules={[
                  {
                    type: 'number',
                    min: 1,
                    max: 1800,
                    message: '超时需在 1 ~ 1800 秒之间',
                  },
                ]}
              >
                <InputNumber
                  min={1}
                  max={1800}
                  step={10}
                  style={{ width: '100%' }}
                  placeholder="30"
                />
              </Form.Item>
            </Col>
            <Col xs={24} sm={12}>
              <Form.Item
                label="失败重试"
                extra="失败后按此次数与间隔重试"
              >
                <Space.Compact style={{ width: '100%' }}>
                  <Form.Item name="retry_count" noStyle>
                    <InputNumber min={0} max={10} placeholder="0" style={{ width: '50%' }} />
                  </Form.Item>
                  <Form.Item name="retry_interval" noStyle>
                    <InputNumber
                      min={0}
                      max={60}
                      step={0.5}
                      placeholder="间隔(秒)"
                      style={{ width: '50%' }}
                    />
                  </Form.Item>
                </Space.Compact>
              </Form.Item>
            </Col>
          </Row>
          <Form.Item name="project_id" label="所属项目">
            <Select
              allowClear
              placeholder="选择项目（可选）"
              options={projects.map((p) => ({ label: p.name, value: p.id }))}
            />
          </Form.Item>
          <Form.Item
            name="headers"
            label="Headers (JSON)"
            rules={[{ validator: jsonFormValidator('Headers', { expectedType: 'object' }) }]}
          >
            <JsonEditor
              rows={2}
              expectedType="object"
              placeholder='{"Content-Type": "application/json"}'
            />
          </Form.Item>
          <Form.Item
            name="params"
            label="Query Params (JSON)"
            rules={[{ validator: jsonFormValidator('Query Params', { expectedType: 'object' }) }]}
          >
            <JsonEditor rows={2} expectedType="object" placeholder='{"page": 1}' />
          </Form.Item>
          <Form.Item
            name="body"
            label={caseRawBody ? 'Body (纯文本)' : 'Body (JSON)'}
            extra={caseRawBody ? 'Content-Type 为非 JSON 类型，Body 将按原文发送，不做 JSON 校验' : undefined}
            rules={[
              {
                validator: (_, value) =>
                  caseRawBody
                    ? Promise.resolve()
                    : jsonFormValidator('Body')(_, value),
              },
            ]}
          >
            <JsonEditor
              rows={4}
              rawText={caseRawBody}
              placeholder={caseRawBody ? '直接输入文本内容，如 SWGDIMAP_ADMIN' : '{"name": "test"}'}
            />
          </Form.Item>

          <Form.Item
            label="导入文件（multipart）"
            extra="接口需要上传文件时在此添加；字段名对应后端接收的参数名"
          >
            <div className="api-case-files">
              <div className="api-case-files-toolbar">
                <label className="api-case-file-picker">
                  <UploadOutlined />
                  <span>选择文件</span>
                  <input
                    type="file"
                    multiple
                    onChange={(event) => {
                      void addCaseFiles(event.target.files);
                      event.target.value = '';
                    }}
                  />
                </label>
                <span className="api-case-files-hint">
                  {caseFiles.length
                    ? `已添加 ${caseFiles.length} 个文件`
                    : '未添加文件，单个文件不超过 10 MB'}
                </span>
              </div>
              {caseFiles.map((file, index) => (
                <div className="api-case-file-row" key={`${file.filename}-${index}`}>
                  <FileOutlined className="api-case-file-icon" />
                  <div className="api-case-file-meta">
                    <span className="api-case-file-name" title={file.filename}>
                      {file.filename}
                    </span>
                    <span className="api-case-file-size">
                      {(file.size / 1024).toFixed(1)} KB
                    </span>
                  </div>
                  <Input
                    className="api-case-file-field"
                    value={file.field}
                    prefix={<PaperClipOutlined />}
                    placeholder="表单字段名"
                    onChange={(event) => updateCaseFileField(index, event.target.value)}
                  />
                  <Button
                    type="text"
                    danger
                    icon={<CloseOutlined />}
                    aria-label={`移除 ${file.filename}`}
                    onClick={() => removeCaseFile(index)}
                  />
                </div>
              ))}
            </div>
          </Form.Item>

          <Divider style={{ margin: '8px 0 12px' }}>响应断言</Divider>
          <Form.List name="assertions">
            {(fields, { add, remove }) => (
              <div>
                {fields.length === 0 && (
                  <div style={{ color: '#6b7280', fontSize: 13, marginBottom: 8 }}>
                    暂未配置断言，执行时只判断请求是否成功。可添加“状态码”“JSONPath”等断言校验响应内容。
                  </div>
                )}
                {fields.map(({ key, name, ...restField }) => {
                  const type = caseForm.getFieldValue([
                    'assertions',
                    name,
                    'assertion_type',
                  ]);
                  const meta = assertionTypeMeta(type);
                  const expectedText = caseForm.getFieldValue([
                    'assertions',
                    name,
                    'expected_text',
                  ]);
                  return (
                    <Row
                      key={key}
                      gutter={8}
                      align="top"
                      style={{ marginBottom: 8 }}
                    >
                      <Col span={6}>
                        <Form.Item
                          {...restField}
                          name={[name, 'assertion_type']}
                          rules={[{ required: true, message: '选择类型' }]}
                          style={{ marginBottom: 0 }}
                        >
                          <Select
                            options={ASSERTION_TYPES.map((t) => ({
                              label: t.label,
                              value: t.value,
                            }))}
                            onChange={(value) => {
                              const defaults = assertionDefaults(value);
                              caseForm.setFieldValue(
                                ['assertions', name],
                                {
                                  assertion_type: value,
                                  ...defaults,
                                  priority:
                                    caseForm.getFieldValue([
                                      'assertions',
                                      name,
                                      'priority',
                                    ]) || 'P1',
                                  order: name,
                                }
                              );
                            }}
                          />
                        </Form.Item>
                      </Col>
                      <Col span={7}>
                        <Form.Item
                          {...restField}
                          name={[name, 'expression']}
                          rules={[
                            {
                              required: meta.needsExpression,
                              message: '填写表达式',
                            },
                          ]}
                          style={{ marginBottom: 0 }}
                        >
                          <Input
                            placeholder={
                              meta.value === 'json_path'
                                ? '$.data.total'
                                : meta.value === 'header'
                                  ? 'Content-Type'
                                  : '（无需填写）'
                            }
                            disabled={!meta.needsExpression}
                          />
                        </Form.Item>
                      </Col>
                      <Col span={4}>
                        <Form.Item
                          {...restField}
                          name={[name, 'operator']}
                          style={{ marginBottom: 0 }}
                        >
                          <Select options={ASSERTION_OPERATORS} />
                        </Form.Item>
                      </Col>
                      <Col span={6}>
                        <Form.Item
                          {...restField}
                          name={[name, 'expected_text']}
                          rules={[{ required: true, message: '填写期望值' }]}
                          style={{ marginBottom: 0 }}
                        >
                          <Input
                            placeholder={
                              meta.value === 'json_schema'
                                ? 'JSON Schema'
                                : meta.value === 'response_time'
                                  ? '1.0'
                                  : '200'
                            }
                            disabled={meta.value === 'json_schema'}
                          />
                        </Form.Item>
                      </Col>
                      <Col span={1}>
                        <Button
                          type="text"
                          danger
                          icon={<DeleteOutlined />}
                          onClick={() => remove(name)}
                        />
                      </Col>
                      {meta.value === 'json_schema' && (
                        <Col span={24}>
                          <Input.TextArea
                            rows={3}
                            style={{ fontFamily: 'monospace', fontSize: 12 }}
                            value={
                              typeof expectedText === 'string'
                                ? expectedText
                                : ''
                            }
                            placeholder='{"type": "object", "required": ["code"]}'
                            onChange={(e) =>
                              caseForm.setFieldValue(
                                ['assertions', name, 'expected_text'],
                                e.target.value
                              )
                            }
                          />
                        </Col>
                      )}
                    </Row>
                  );
                })}
                <Button
                  type="dashed"
                  block
                  icon={<PlusOutlined />}
                  onClick={() =>
                    add({
                      assertion_type: 'status_code',
                      expression: '',
                      operator: 'eq',
                      expected_text: '200',
                      priority: 'P1',
                      order: fields.length,
                    })
                  }
                >
                  添加断言
                </Button>
              </div>
            )}
          </Form.List>
        </Form>
      </Modal>

      {/* 移动到项目 Modal */}
      <Modal
        title={`移动 ${selectedRowKeys.length} 个接口到项目`}
        open={moveModalOpen}
        onOk={confirmMove}
        confirmLoading={moving}
        onCancel={closeMoveModal}
        destroyOnHidden
      >
        <div style={{ marginBottom: 12, color: '#6b7280' }}>
          选择目标项目及其分组；不指定分组时，接口将落到该项目的未分组。
        </div>
        <div style={{ marginBottom: 6, fontWeight: 600 }}>目标项目</div>
        <Select
          value={moveTargetId || undefined}
          onChange={(value) => {
            setMoveTargetId(value);
            setMoveCaseGroupTarget('');
          }}
          style={{ width: '100%', marginBottom: 14 }}
          placeholder="选择目标项目"
          showSearch
          optionFilterProp="label"
          options={[
            { value: '__none__', label: '移出项目（变为未分类）' },
            ...projects.map((p) => ({ value: p.id, label: p.name })),
          ]}
        />
        <div style={{ marginBottom: 6, fontWeight: 600 }}>目标分组</div>
        <Select
          value={moveCaseGroupTarget}
          onChange={setMoveCaseGroupTarget}
          style={{ width: '100%' }}
          placeholder={
            moveTargetId && moveTargetId !== '__none__'
              ? '不指定分组（未分组）'
              : '请先选择目标项目'
          }
          disabled={!moveTargetId || moveTargetId === '__none__'}
          loading={moveGroupsLoading}
          showSearch
          optionFilterProp="label"
          options={moveGroupOptions}
        />
      </Modal>

      {/* 单次执行结果 Modal */}
      <Modal
        title={`执行结果 · ${singleResult?.title || ''}`}
        open={singleResult?.visible || false}
        onCancel={() =>
          setSingleResult((prev) => (prev ? { ...prev, visible: false } : null))
        }
        footer={
          <Button
            type="primary"
            onClick={() =>
              setSingleResult((prev) =>
                prev ? { ...prev, visible: false } : null
              )
            }
          >
            关闭
          </Button>
        }
        width={1220}
        destroyOnHidden
      >
        {singleResult && <ExecutionResultView result={singleResult.result} />}
      </Modal>

      {/* 批量执行选择 Modal */}
      <Modal
        title="批量执行接口"
        open={batchModalOpen}
        onCancel={() => setBatchModalOpen(false)}
        width={820}
        destroyOnHidden
        footer={[
          <Button key="cancel" onClick={() => setBatchModalOpen(false)}>
            取消
          </Button>,
          <Button
            key="run"
            type="primary"
            icon={<ThunderboltOutlined />}
            loading={batchExecuting}
            disabled={selectedRowKeys.length === 0}
            onClick={handleBatchExecute}
          >
            执行 {selectedRowKeys.length} 个接口
          </Button>,
        ]}
      >
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            flexWrap: 'wrap',
            gap: 12,
            marginBottom: 12,
          }}
        >
          <span style={{ color: '#64748b', fontSize: 13 }}>
            {batchViewGroupPath
              ? `模块「${splitGroupPath(batchViewGroupPath).leaf}」下 ${batchVisibleCases.length} 个接口`
              : `当前筛选 ${filtered.length} 个接口`}
            ，已选 {selectedRowKeys.length} 个
          </span>
          <Space size={8} wrap>
            <Segmented
              size="small"
              value={batchSelectionMode}
              onChange={(value) =>
                setBatchSelectionMode(value as 'append' | 'replace')
              }
              options={[
                { label: '追加', value: 'append' },
                { label: '替换', value: 'replace' },
              ]}
              title="「全选本模块」时：追加到当前勾选，或替换当前勾选"
            />
            <Select
              size="small"
              showSearch
              allowClear
              placeholder="选择模块（含子分组）"
              style={{ width: 240 }}
              value={batchViewGroupPath}
              optionFilterProp="label"
              options={batchGroupOptions}
              onChange={(value) => {
                // 只切换下方展示的模块；勾选用复选框或「全选本模块」
                setBatchViewGroupPath(value || undefined);
              }}
            />
            <Button
              size="small"
              onClick={() => {
                const ids = batchVisibleCases.map((item) => item.id);
                if (batchSelectionMode === 'replace') {
                  setSelectedRowKeys(ids);
                  return;
                }
                // 追加：并进已有勾选，且不产生重复
                setSelectedRowKeys(Array.from(new Set([...selectedRowKeys, ...ids])));
              }}
            >
              {batchViewGroupPath ? '全选本模块' : '全选当前筛选'}
            </Button>
            <Button size="small" onClick={() => setSelectedRowKeys([])}>
              清空
            </Button>
          </Space>
        </div>
        <Table<TestCase>
          rowKey="id"
          size="small"
          dataSource={batchVisibleCases}
          pagination={false}
          scroll={{ y: 320 }}
          rowSelection={{
            selectedRowKeys,
            onChange: (keys) => setSelectedRowKeys(keys as string[]),
            // 保留跨模块的已选项，勾选框只反映当前可见行
            preserveSelectedRowKeys: true,
          }}
          columns={[
            { title: '方法', dataIndex: 'method', width: 76 },
            { title: '接口名称', dataIndex: 'title', ellipsis: true },
            {
              title: '分组',
              dataIndex: 'group_path',
              width: 220,
              ellipsis: true,
              render: (value: string) =>
                value ? (
                  <Tooltip
                    title={
                      batchViewGroupPath === value
                        ? '当前已只看该模块，点击取消筛选'
                        : '点击只看该模块下的接口（含子分组）'
                    }
                  >
                    <a
                      onClick={() => {
                        // 点分组名只收窄列表，勾选交给复选框/全选，语义更清楚
                        focusGroupPath(batchViewGroupPath === value ? '' : value);
                      }}
                      style={{
                        color: batchViewGroupPath === value ? '#1677ff' : undefined,
                        fontWeight: batchViewGroupPath === value ? 600 : undefined,
                      }}
                    >
                      {splitGroupPath(value).leaf}
                    </a>
                  </Tooltip>
                ) : (
                  '-'
                ),
            },
          ]}
        />
      </Modal>

      {/* 批量执行结果 Modal */}
      <Modal
        title="批量执行结果"
        open={batchResults?.visible || false}
        onCancel={() => setBatchResults(null)}
        footer={<Button type="primary" onClick={() => setBatchResults(null)}>关闭</Button>}
        width={860}
      >
        {batchResults && (
          <div>
            <div style={{ display: 'flex', gap: 24, marginBottom: 16 }}>
              <div>
                <div style={{ fontSize: 28, fontWeight: 700 }}>{batchResults.total}</div>
                <div style={{ color: '#6b7280' }}>总计</div>
              </div>
              <div>
                <div style={{ fontSize: 28, fontWeight: 700, color: '#52c41a' }}>{batchResults.passed}</div>
                <div style={{ color: '#6b7280' }}>通过</div>
              </div>
              <div>
                <div style={{ fontSize: 28, fontWeight: 700, color: '#ff4d4f' }}>{batchResults.failed}</div>
                <div style={{ color: '#6b7280' }}>失败</div>
              </div>
              <div>
                <div style={{ fontSize: 28, fontWeight: 700, color: '#faad14' }}>{batchResults.error}</div>
                <div style={{ color: '#6b7280' }}>错误</div>
              </div>
              <div style={{ flex: 1 }}>
                <Progress
                  percent={batchResults.total > 0 ? Math.round((batchResults.passed / batchResults.total) * 100) : 0}
                  strokeColor="#52c41a"
                  format={(p) => `${p}%`}
                />
              </div>
            </div>
            <Table
              dataSource={batchResults.results}
              rowKey="case_id"
              size="small"
              pagination={{ pageSize: 10 }}
              columns={[
                {
                  title: '状态',
                  dataIndex: 'status',
                  width: 80,
                  render: (s: string) => (
                    <Badge color={statusBadge[s] || '#d9d9d9'} text={statusLabel[s] || s} />
                  ),
                },
                { title: '标题', dataIndex: 'title', ellipsis: true },
                {
                  title: '方法',
                  dataIndex: 'method',
                  width: 70,
                  render: (m: string) => m ? <Tag color={methodColor[m] || 'default'}>{m}</Tag> : '-',
                },
                { title: '状态码', dataIndex: 'status_code', width: 80 },
                {
                  title: '耗时(s)',
                  dataIndex: 'duration',
                  width: 80,
                  render: (d: number) => d ? d.toFixed(3) : '-',
                },
                {
                  title: '错误',
                  dataIndex: 'error',
                  ellipsis: true,
                  render: (e: string) => e ? <span style={{ color: '#ff4d4f' }}>{e}</span> : '-',
                },
                {
                  title: '操作',
                  width: 80,
                  render: (_: unknown, record: any) => (
                    <Button
                      type="link"
                      size="small"
                      disabled={!record.history_id}
                      onClick={() => openBatchDetail(record)}
                    >
                      详情
                    </Button>
                  ),
                },
              ]}
            />
          </div>
        )}
      </Modal>

      {/* 批量执行单条详情 Modal */}
      <Modal
        title={batchDetail ? `执行详情 · ${batchDetail.title}` : '执行详情'}
        open={batchDetail != null}
        onCancel={() => setBatchDetail(null)}
        footer={
          <Button type="primary" onClick={() => setBatchDetail(null)}>
            关闭
          </Button>
        }
        width={1220}
        destroyOnHidden
      >
        {batchDetail?.loading ? (
          <div style={{ textAlign: 'center', padding: 48 }}>
            <Spin />
          </div>
        ) : (
          batchDetail?.result && <ExecutionResultView result={batchDetail.result} />
        )}
      </Modal>

      {/* 执行历史 Modal：某条接口的历次调用记录 */}
      <Modal
        title={`执行历史 · ${execHistoryCaseTitle}`}
        open={execHistoryOpen}
        onCancel={() => setExecHistoryOpen(false)}
        footer={
          <Button type="primary" onClick={() => setExecHistoryOpen(false)}>
            关闭
          </Button>
        }
        width={860}
      >
        <Table
          rowKey={(row: any) => row.id}
          size="small"
          loading={execHistoryLoading}
          dataSource={execHistoryRows}
          // 整行可点击查看完整详情；光标提示可点
          onRow={(record: any) => ({
            onClick: () => void openExecHistoryDetail(record.id),
            style: { cursor: 'pointer' },
          })}
          locale={{
            emptyText: (
              <Empty
                image={Empty.PRESENTED_IMAGE_SIMPLE}
                description="这条接口还没有执行记录，点「执行」跑一次即可"
              />
            ),
          }}
          pagination={{ pageSize: 10, showSizeChanger: false }}
          columns={[
            {
              title: '执行时间',
              dataIndex: 'executed_at',
              width: 170,
              render: (value: string) =>
                value ? new Date(value).toLocaleString('zh-CN') : '-',
            },
            {
              title: '结果',
              dataIndex: 'status',
              width: 90,
              render: (value: string) => (
                <Badge
                  status={
                    value === 'passed'
                      ? 'success'
                      : value === 'failed'
                        ? 'error'
                        : 'warning'
                  }
                  text={
                    value === 'passed'
                      ? '通过'
                      : value === 'failed'
                        ? '失败'
                        : value === 'error'
                          ? '错误'
                          : value
                  }
                />
              ),
            },
            {
              title: 'HTTP 状态',
              dataIndex: 'status_code',
              width: 100,
              render: (value: number | null) => value ?? '-',
            },
            {
              title: '耗时',
              dataIndex: 'duration',
              width: 100,
              render: (value: number) =>
                typeof value === 'number'
                  ? `${Math.round(value * 1000)} ms`
                  : '-',
            },
            {
              title: '方法',
              dataIndex: 'method',
              width: 80,
            },
            {
              title: 'URL',
              dataIndex: 'url',
              ellipsis: true,
            },
            {
              title: '操作',
              width: 90,
              render: (_: unknown, record: any) => (
                <Button
                  type="link"
                  size="small"
                  onClick={(event) => {
                    // 阻止冒泡，避免与整行点击重复触发
                    event.stopPropagation();
                    void openExecHistoryDetail(record.id);
                  }}
                >
                  详情
                </Button>
              ),
            },
          ]}
        />
      </Modal>

      {/* 执行详情 Modal：某一次调用的完整请求与响应 */}
      <Modal
        title="执行详情"
        open={Boolean(execHistoryDetail)}
        onCancel={() => {
          setExecHistoryDetail(null);
          setExecHistoryDetailLoading(false);
        }}
        footer={
          <Button
            type="primary"
            onClick={() => {
              setExecHistoryDetail(null);
              setExecHistoryDetailLoading(false);
            }}
          >
            关闭
          </Button>
        }
        width={920}
      >
        {execHistoryDetailLoading ? (
          <div style={{ textAlign: 'center', padding: 48 }}>
            <Spin />
          </div>
        ) : (
          execHistoryDetail && (
            <ExecutionResultView
              result={{
                test_case_id: execHistoryDetail.test_case_id || '',
                status: execHistoryDetail.status || 'passed',
                duration: execHistoryDetail.duration || 0,
                request: {
                  method: execHistoryDetail.method,
                  url: execHistoryDetail.url,
                  headers: execHistoryDetail.headers || {},
                  params: execHistoryDetail.params || {},
                  body: execHistoryDetail.body ?? null,
                },
                response:
                  execHistoryDetail.status_code != null
                    ? {
                        status_code: execHistoryDetail.status_code,
                        headers: execHistoryDetail.response_headers || {},
                        body: execHistoryDetail.response_body ?? null,
                        elapsed: execHistoryDetail.duration || 0,
                        text:
                          typeof execHistoryDetail.response_text === 'string'
                            ? execHistoryDetail.response_text
                            : '',
                      }
                    : null,
                assertion_results: execHistoryDetail.assertion_results || [],
                extracted_variables: execHistoryDetail.extracted_variables || [],
                error_message: execHistoryDetail.error_message || null,
                executed_at: execHistoryDetail.executed_at || '',
              }}
            />
          )
        )}
      </Modal>

      {/* 修改历史 Modal */}
      <Modal
        title="接口变更历史"
        open={changeLogOpen}
        onCancel={() => setChangeLogOpen(false)}
        footer={<Button type="primary" onClick={() => setChangeLogOpen(false)}>关闭</Button>}
        width={640}
        destroyOnHidden
      >
        {changeLogLoading ? (
          <div style={{ textAlign: 'center', padding: 40 }}>
            <Spin description="加载中..." />
          </div>
        ) : changeLogs.length === 0 ? (
          <Empty description="暂无变更历史" />
        ) : (
          <Timeline
            items={changeLogs.map((log: any) => {
              const op = log.operation || log.action || log.op_type || 'updated';
              const opColorMap: Record<string, string> = {
                created: 'green',
                updated: 'blue',
                deleted: 'red',
              };
              const opLabelMap: Record<string, string> = {
                created: '创建',
                updated: '更新',
                deleted: '删除',
              };
              const time = log.created_at || log.changed_at || log.updated_at || log.time;
              const fields =
                log.changed_fields || log.fields || log.changes || log.diff;
              return {
                color: opColorMap[op] || 'blue',
                children: (
                  <div>
                    <div style={{ fontWeight: 600 }}>
                      <Tag color={opColorMap[op] || 'blue'}>
                        {opLabelMap[op] || op}
                      </Tag>
                      {time ? new Date(time).toLocaleString('zh-CN') : ''}
                    </div>
                    {log.operator && (
                      <div style={{ color: '#6b7280', fontSize: 12, marginTop: 4 }}>
                        操作人：{log.operator}
                      </div>
                    )}
                    {fields && (
                      <div style={{ marginTop: 4, fontSize: 13 }}>
                        {typeof fields === 'string' ? (
                          <span>{fields}</span>
                        ) : Array.isArray(fields) ? (
                          fields.map((f: any, i: number) => (
                            <Tag key={i} style={{ marginBottom: 4 }}>
                              {typeof f === 'string' ? f : JSON.stringify(f)}
                            </Tag>
                          ))
                        ) : (
                          Object.entries(fields).map(([k, v]: [string, any]) => (
                            <div key={k} style={{ marginBottom: 2 }}>
                              <span style={{ color: '#6b7280' }}>{k}：</span>
                              <span>{typeof v === 'object' ? JSON.stringify(v) : String(v)}</span>
                            </div>
                          ))
                        )}
                      </div>
                    )}
                    {log.description && (
                      <div style={{ marginTop: 4, color: '#374151', fontSize: 13 }}>
                        {log.description}
                      </div>
                    )}
                  </div>
                ),
              };
            })}
          />
        )}
      </Modal>

      {/* 新建/编辑分组 Modal */}
      <Modal
        title={editingGroup ? '编辑分组' : '新建分组'}
        open={groupModalOpen}
        onOk={handleSaveGroup}
        confirmLoading={groupSaving}
        onCancel={() => setGroupModalOpen(false)}
        destroyOnHidden
      >
        {editingGroup?.derived && (
          <div style={{ marginBottom: 12, color: '#6b7280' }}>
            该分组当前由接口的分组路径推导而来。保存后会登记为正式分组，
            并同步更新其下所有接口的分组路径。
          </div>
        )}
        <Form form={groupForm} layout="vertical">
          <Form.Item
            name="name"
            label="分组名称"
            rules={[{ required: true, message: '请输入分组名称' }]}
          >
            <Input placeholder="如：ApiType 码表（不能包含 /）" />
          </Form.Item>
          <Form.Item
            name="parent_path"
            label="上级分组"
            extra="留空为顶级模块；选择或输入已有分组路径"
          >
            <Select
              allowClear
              showSearch
              placeholder="顶级模块"
              options={[
                { value: '', label: '顶级模块' },
                ...groupOptions.map((path) => ({ value: path, label: path })),
              ]}
            />
          </Form.Item>
          <Form.Item name="description" label="说明">
            <Input.TextArea rows={2} placeholder="可选：这个分组存放哪些接口" />
          </Form.Item>
        </Form>
      </Modal>

      {/* 移动到分组 Modal（目录树视图右键菜单） */}
      <Modal
        title={`移动分组 "${moveGroupSource || '未分组'}" 到新分组`}
        open={moveGroupModalOpen}
        onOk={() => handleMoveGroup(moveGroupSource, moveGroupTarget)}
        confirmLoading={movingGroup}
        onCancel={() => {
          setMoveGroupModalOpen(false);
          setMoveGroupTarget('');
        }}
        destroyOnHidden
      >
        <div style={{ marginBottom: 12, color: '#6b7280' }}>
          该分组下的所有接口将被移动到新的分组路径。输入新的分组路径（如“用户管理/认证”），留空则移到未分组。
        </div>
        <Input
          value={moveGroupTarget}
          onChange={(e) => setMoveGroupTarget(e.target.value)}
          placeholder="如：用户管理/认证（留空则移到未分组）"
        />
      </Modal>
    </div>
  );
}
