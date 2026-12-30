import { useContext, useEffect, useMemo, useRef, useState, type Key, type ReactNode } from 'react';
import { QueryClientContext } from '@tanstack/react-query';
import {
  AutoComplete,
  Button,
  Checkbox,
  Form,
  Input,
  Modal,
  Select,
  Tabs,
  Upload,
  message,
} from 'antd';
import {
  CloseOutlined,
  EyeOutlined,
  FileOutlined,
  FileTextOutlined,
  InboxOutlined,
  PlusOutlined,
  SearchOutlined,
  UploadOutlined,
} from '@ant-design/icons';
import { useNavigate } from 'react-router-dom';
import {
  apiGroupApi,
  captureApi,
  importApi,
  projectApi,
  type CapturedEndpoint,
  type ImportedEndpoint,
} from '../services/api';
import type { Project, ProjectCreate } from '../types';
import { useOptionalWorkspace } from '../contexts/WorkspaceContext';
import { workbenchQueryKeys } from '../features/api-workbench/hooks/useApiTreeQuery';
import JsonEditor from '../components/JsonEditor';
import { parseJsonText } from '../utils/json';
import ImportPreviewPanel from '../features/api-workbench/components/import/ImportPreviewPanel';
import {
  IMPORT_SOURCES,
  formatFileSize,
  normalizePathSignature,
  toPreviewRows,
  type ImportSourceKey,
} from '../features/api-workbench/components/import/importSourceMeta';
import '../features/api-workbench/styles/import-studio.css';

export interface ImportPageProps {
  embedded?: boolean;
  defaultProjectId?: string | null;
  onImportSuccess?: (info: {
    source: 'openapi' | 'capture' | 'har' | 'postman' | 'document';
    createdCount: number;
    projectId?: string | null;
  }) => void;
  onNavigateToWorkbench?: () => void;
  onProjectCreated?: (projectId: string) => void;
}

export default function ImportPage({
  embedded = false,
  defaultProjectId,
  onImportSuccess,
  onNavigateToWorkbench,
  onProjectCreated,
}: ImportPageProps = {}) {
  const navigate = useNavigate();
  const workspace = useOptionalWorkspace();
  const queryClient = useContext(QueryClientContext);
  const resolvedDefaultProjectId =
    defaultProjectId ?? workspace?.selectedProjectId ?? undefined;

  const [activeTab, setActiveTab] = useState<ImportSourceKey>('url');

  // OpenAPI（URL / JSON 共用）
  const [url, setUrl] = useState('http://localhost:8000/api/v1/openapi.json');
  const [baseUrl, setBaseUrl] = useState('http://localhost:8000');
  const [pathPrefix, setPathPrefix] = useState('');
  const [openapiProjectId, setOpenapiProjectId] = useState<string | undefined>(
    resolvedDefaultProjectId
  );
  const [openapiGroupPath, setOpenapiGroupPath] = useState('');
  const [specJson, setSpecJson] = useState('');
  const [specFileName, setSpecFileName] = useState('');
  const [loading, setLoading] = useState(false);
  const [importing, setImporting] = useState(false);
  const [endpoints, setEndpoints] = useState<ImportedEndpoint[]>([]);
  const [selectedKeys, setSelectedKeys] = useState<Key[]>([]);
  const [hasPreviewed, setHasPreviewed] = useState(false);
  const jsonFileInputRef = useRef<HTMLInputElement>(null);

  // 页面抓取
  const [scanUrl, setScanUrl] = useState('');
  const [scanBaseUrl, setScanBaseUrl] = useState('');
  const [scanProjectId, setScanProjectId] = useState<string | undefined>(
    resolvedDefaultProjectId
  );
  const [scanGroupPath, setScanGroupPath] = useState('');
  const [scanLoading, setScanLoading] = useState(false);
  const [scanImporting, setScanImporting] = useState(false);
  const [scanEndpoints, setScanEndpoints] = useState<CapturedEndpoint[]>([]);
  const [scanSelectedKeys, setScanSelectedKeys] = useState<Key[]>([]);
  const [scanHasResults, setScanHasResults] = useState(false);

  // HAR 抓包导入
  const [harContent, setHarContent] = useState<any>(null);
  const [harFileName, setHarFileName] = useState('');
  const [harFileSize, setHarFileSize] = useState(0);
  const [harDomainFilter, setHarDomainFilter] = useState('');
  const [harMethodFilter, setHarMethodFilter] = useState<string | undefined>(undefined);
  const [harExcludeStatic, setHarExcludeStatic] = useState(true);
  const [harUseFullUrl, setHarUseFullUrl] = useState(false);
  const [harProjectId, setHarProjectId] = useState<string | undefined>(
    resolvedDefaultProjectId
  );
  const [harGroupPath, setHarGroupPath] = useState('');
  const [harLoading, setHarLoading] = useState(false);
  const [harImporting, setHarImporting] = useState(false);
  const [harInterfaces, setHarInterfaces] = useState<any[]>([]);
  const [harSelectedKeys, setHarSelectedKeys] = useState<Key[]>([]);
  const [harHasResults, setHarHasResults] = useState(false);
  const [harFilteredOutCount, setHarFilteredOutCount] = useState(0);

  // Postman Collection 导入
  const [postmanCollection, setPostmanCollection] = useState<any>(null);
  const [postmanFileName, setPostmanFileName] = useState('');
  const [postmanFileSize, setPostmanFileSize] = useState(0);
  const [postmanToken, setPostmanToken] = useState('');
  const [postmanProjectId, setPostmanProjectId] = useState<string | undefined>(
    resolvedDefaultProjectId
  );
  const [postmanGroupPath, setPostmanGroupPath] = useState('');
  const [postmanImportVariables, setPostmanImportVariables] = useState(true);
  const [postmanLoading, setPostmanLoading] = useState(false);
  const [postmanImporting, setPostmanImporting] = useState(false);
  const [postmanInterfaces, setPostmanInterfaces] = useState<any[]>([]);
  const [postmanSelectedKeys, setPostmanSelectedKeys] = useState<Key[]>([]);
  const [postmanSummary, setPostmanSummary] = useState<{
    total: number;
    groups: string[];
    methods: Record<string, number>;
    warnings: string[];
    unresolved: string[];
    uploadCount: number;
  } | null>(null);

  // Word / Excel 文档导入
  const [documentFile, setDocumentFile] = useState<File | null>(null);
  const [documentFileName, setDocumentFileName] = useState('');
  const [documentFileSize, setDocumentFileSize] = useState(0);
  const [documentBaseUrl, setDocumentBaseUrl] = useState('http://localhost:8000');
  const [documentPathPrefix, setDocumentPathPrefix] = useState('');
  const [documentProjectId, setDocumentProjectId] = useState<string | undefined>(
    resolvedDefaultProjectId
  );
  const [documentGroupPath, setDocumentGroupPath] = useState('');
  const [documentLoading, setDocumentLoading] = useState(false);
  const [documentImporting, setDocumentImporting] = useState(false);
  const [documentInterfaces, setDocumentInterfaces] = useState<any[]>([]);
  const [documentSelectedKeys, setDocumentSelectedKeys] = useState<Key[]>([]);
  const [documentSummary, setDocumentSummary] = useState<{
    fileType: string;
    groups: string[];
    methods: Record<string, number>;
    warnings: string[];
  } | null>(null);

  // 项目、分组与重复检测
  const [projects, setProjects] = useState<Project[]>([]);
  const [projectGroups, setProjectGroups] = useState<Array<{ path: string; case_count: number }>>([]);
  const [existingSignatures, setExistingSignatures] = useState<Set<string>>(() => new Set());
  const [projectModalOpen, setProjectModalOpen] = useState(false);
  const [creatingProject, setCreatingProject] = useState(false);
  const [projectForm] = Form.useForm<ProjectCreate>();

  const activeProjectId =
    activeTab === 'capture'
      ? scanProjectId
      : activeTab === 'har'
        ? harProjectId
        : activeTab === 'postman'
          ? postmanProjectId
          : activeTab === 'document'
            ? documentProjectId
            : openapiProjectId;

  const activeGroupPath =
    activeTab === 'capture'
      ? scanGroupPath
      : activeTab === 'har'
        ? harGroupPath
        : activeTab === 'postman'
          ? postmanGroupPath
          : activeTab === 'document'
            ? documentGroupPath
            : openapiGroupPath;

  const activeProjectName = useMemo(
    () => projects.find((p) => p.id === activeProjectId)?.name,
    [activeProjectId, projects]
  );

  async function loadProjects() {
    try {
      const res = await projectApi.listAll();
      setProjects(res.data || []);
    } catch (e: any) {
      message.error(e.message);
    }
  }

  useEffect(() => {
    void loadProjects();
  }, []);

  const prevDefaultProjectRef = useRef<string | undefined>(resolvedDefaultProjectId);
  const postmanProjectIdRef = useRef<string | undefined>(postmanProjectId);

  useEffect(() => {
    postmanProjectIdRef.current = postmanProjectId;
  }, [postmanProjectId]);

  useEffect(() => {
    const prevDefault = prevDefaultProjectRef.current;
    if (resolvedDefaultProjectId === prevDefault) return;
    prevDefaultProjectRef.current = resolvedDefaultProjectId;
    const shouldSync = (current: string | undefined) =>
      current === undefined || current === prevDefault;
    setOpenapiProjectId((prev) =>
      shouldSync(prev) ? resolvedDefaultProjectId : prev
    );
    setScanProjectId((prev) =>
      shouldSync(prev) ? resolvedDefaultProjectId : prev
    );
    setHarProjectId((prev) =>
      shouldSync(prev) ? resolvedDefaultProjectId : prev
    );
    if (shouldSync(postmanProjectIdRef.current)) {
      setPostmanProjectId(resolvedDefaultProjectId);
      setPostmanGroupPath('');
    }
    setDocumentProjectId((prev) =>
      shouldSync(prev) ? resolvedDefaultProjectId : prev
    );
  }, [resolvedDefaultProjectId]);

  // 随当前 tab 所选项目加载已有分组
  useEffect(() => {
    let active = true;
    apiGroupApi
      .list(activeProjectId ? { project_id: activeProjectId } : {})
      .then((res) => {
        if (active) setProjectGroups(res.groups || []);
      })
      .catch(() => {
        if (active) setProjectGroups([]);
      });
    return () => {
      active = false;
    };
  }, [activeProjectId]);

  // 随当前 tab 所选项目加载已有接口签名，用于预览时标记重复（保护测试 mock 缺少 testCaseApi）
  useEffect(() => {
    let active = true;
    if (!activeProjectId) {
      setExistingSignatures(new Set());
      return () => {
        active = false;
      };
    }
    void (async () => {
      try {
        const mod = await import('../services/api');
        const listFn = mod.testCaseApi?.list;
        if (typeof listFn !== 'function') {
          if (active) setExistingSignatures(new Set());
          return;
        }
        const res = await listFn({ page: 1, page_size: 500, project_id: activeProjectId });
        if (!active) return;
        const list = Array.isArray(res?.data) ? res.data : [];
        const sigs = new Set<string>();
        for (const tc of list) {
          sigs.add(normalizePathSignature(tc.method, tc.url));
        }
        setExistingSignatures(sigs);
      } catch {
        if (active) setExistingSignatures(new Set());
      }
    })();
    return () => {
      active = false;
    };
  }, [activeProjectId]);

  function handleImportCompleted(opts: {
    source: 'openapi' | 'capture' | 'har' | 'postman' | 'document';
    createdCount: number;
    projectId?: string | null;
    content: ReactNode;
  }) {
    void queryClient?.invalidateQueries({ queryKey: workbenchQueryKeys.all });
    onImportSuccess?.({
      source: opts.source,
      createdCount: opts.createdCount,
      projectId: opts.projectId,
    });
    Modal.success({
      title: '导入完成',
      okText: embedded ? '返回调试工作台' : '前往 API 工作台',
      content: opts.content,
      onOk: () => {
        if (
          opts.projectId &&
          workspace?.setSelectedProjectId &&
          opts.projectId !== workspace.selectedProjectId
        ) {
          workspace.setSelectedProjectId(opts.projectId);
        }
        if (onNavigateToWorkbench) {
          onNavigateToWorkbench();
        } else {
          navigate('/api-workbench');
        }
      },
    });
  }

  function handleSetActiveProject(value: string | undefined) {
    if (activeTab === 'capture') {
      setScanProjectId(value);
      setScanGroupPath('');
    } else if (activeTab === 'har') {
      setHarProjectId(value);
      setHarGroupPath('');
    } else if (activeTab === 'postman') {
      setPostmanProjectId(value);
      setPostmanGroupPath('');
    } else if (activeTab === 'document') {
      setDocumentProjectId(value);
      setDocumentGroupPath('');
    } else {
      setOpenapiProjectId(value);
      setOpenapiGroupPath('');
    }
  }

  function handleSetActiveGroup(value: string) {
    if (activeTab === 'capture') setScanGroupPath(value);
    else if (activeTab === 'har') setHarGroupPath(value);
    else if (activeTab === 'postman') setPostmanGroupPath(value);
    else if (activeTab === 'document') setDocumentGroupPath(value);
    else setOpenapiGroupPath(value);
  }

  // OpenAPI 预览
  async function handlePreview() {
    setLoading(true);
    setEndpoints([]);
    setSelectedKeys([]);
    setHasPreviewed(false);
    try {
      const data: any = {
        base_url: baseUrl,
        path_prefix: pathPrefix,
        root_group_path: openapiGroupPath.trim() || null,
      };
      if (activeTab === 'url') {
        if (!url.trim()) {
          message.warning('请输入 OpenAPI 文档 URL');
          setLoading(false);
          return;
        }
        data.url = url.trim();
      } else {
        if (!specJson.trim()) {
          message.warning('请粘贴 OpenAPI JSON');
          setLoading(false);
          return;
        }
        try {
          data.spec = parseJsonText(specJson, 'OpenAPI JSON', {
            allowEmpty: false,
            expectedType: 'object',
          });
        } catch {
          message.error('JSON 格式不正确');
          setLoading(false);
          return;
        }
      }

      const res = await importApi.preview(data);
      if (res.data.error) {
        message.error(res.data.error);
      } else {
        const list = res.data.endpoints || [];
        setEndpoints(list);
        setSelectedKeys(list.map((_, i) => i));
        setHasPreviewed(true);
        message.success(`解析到 ${res.data.total} 个接口`);
      }
    } catch (e: any) {
      message.error(e.message);
    } finally {
      setLoading(false);
    }
  }

  // OpenAPI 导入（仅提交勾选项）
  async function handleImport() {
    if (selectedKeys.length === 0) {
      message.warning('请至少选择一个接口');
      return;
    }
    setImporting(true);
    try {
      const selected = selectedKeys
        .map((k) => endpoints[Number(k)])
        .filter(Boolean);
      const data: any = {
        base_url: baseUrl,
        path_prefix: pathPrefix,
        preview_only: false,
        project_id: openapiProjectId || undefined,
        root_group_path: openapiGroupPath.trim() || null,
        selected_endpoints: selected,
      };
      if (activeTab === 'url') {
        data.url = url.trim();
      } else if (specJson.trim()) {
        try {
          data.spec = parseJsonText(specJson, 'OpenAPI JSON', {
            allowEmpty: false,
            expectedType: 'object',
          });
        } catch {
          message.error('JSON 格式不正确');
          setImporting(false);
          return;
        }
      }

      const res = await importApi.importOpenapi(data);
      if (res.data.error) {
        message.error(res.data.error);
      } else {
        message.success(`成功导入 ${res.data.created} 个测试用例`);
        handleImportCompleted({
          source: 'openapi',
          createdCount: res.data.created,
          projectId: openapiProjectId || null,
          content: (
            <div>
              <p>共勾选 {selected.length} 个接口，成功创建 {res.data.created} 个测试用例</p>
              <p style={{ marginTop: 12 }}>你现在可以前往 API 工作台查看并调试它们。</p>
            </div>
          ),
        });
      }
    } catch (e: any) {
      message.error(e.message);
    } finally {
      setImporting(false);
    }
  }

  // 页面抓取：扫描
  async function handleScan() {
    if (!scanUrl.trim()) {
      message.warning('请输入要抓取的页面 URL');
      return;
    }
    setScanLoading(true);
    setScanEndpoints([]);
    setScanSelectedKeys([]);
    setScanHasResults(false);
    try {
      const res = await captureApi.scan({
        url: scanUrl.trim(),
        base_url: scanBaseUrl.trim() || undefined,
      });
      if (res.data.error) {
        message.error(res.data.error);
      } else {
        const list = res.data.endpoints || [];
        setScanEndpoints(list);
        setScanSelectedKeys(list.map((_, i) => i));
        setScanHasResults(true);
        message.success(`扫描到 ${res.data.total} 个接口`);
      }
    } catch (e: any) {
      message.error(e.message);
    } finally {
      setScanLoading(false);
    }
  }

  // 页面抓取：导入
  async function handleCaptureImport() {
    if (scanSelectedKeys.length === 0) {
      message.warning('请至少选择一个接口');
      return;
    }
    if (!scanProjectId) {
      message.warning('请选择要导入到的项目');
      return;
    }
    setScanImporting(true);
    try {
      const selected = scanSelectedKeys
        .map((k) => scanEndpoints[Number(k)])
        .filter(Boolean);
      const res = await captureApi.import({
        project_id: scanProjectId,
        base_url: scanBaseUrl.trim() || undefined,
        endpoints: selected,
        root_group_path: scanGroupPath.trim() || null,
      });
      message.success(`成功导入 ${res.data.created} 个接口`);
      handleImportCompleted({
        source: 'capture',
        createdCount: res.data.created,
        projectId: scanProjectId || null,
        content: (
          <div>
            <p>成功创建 {res.data.created} 个测试用例</p>
            <p style={{ marginTop: 12 }}>你现在可以前往 API 工作台查看并调试它们。</p>
          </div>
        ),
      });
    } catch (e: any) {
      message.error(e.message);
    } finally {
      setScanImporting(false);
    }
  }

  // HAR 抓包：预览
  async function handleHarPreview() {
    if (!harContent) {
      message.warning('请先上传 HAR 文件');
      return;
    }
    setHarLoading(true);
    setHarInterfaces([]);
    setHarSelectedKeys([]);
    setHarHasResults(false);
    setHarFilteredOutCount(0);
    try {
      const res = await importApi.previewHar({
        har_content: harContent,
        domain_filter: harDomainFilter.trim() || undefined,
        method_filter: harMethodFilter || undefined,
        exclude_static: harExcludeStatic,
      });
      if (res.data.error) {
        message.error(res.data.error);
      } else {
        const list = res.data.interfaces || [];
        setHarInterfaces(list);
        setHarSelectedKeys(list.map((_, i) => i));
        setHarFilteredOutCount(res.data.filtered_out_count ?? 0);
        setHarHasResults(true);
        message.success(`解析到 ${res.data.total} 个接口`);
      }
    } catch (e: any) {
      message.error(e.message);
    } finally {
      setHarLoading(false);
    }
  }

  // HAR 抓包：导入
  async function handleHarImport() {
    if (harSelectedKeys.length === 0) {
      message.warning('请至少选择一个接口');
      return;
    }
    setHarImporting(true);
    try {
      const selected = harSelectedKeys
        .map((k) => harInterfaces[Number(k)])
        .filter(Boolean);
      const res = await importApi.importHar({
        selected_interfaces: selected,
        project_id: harProjectId || undefined,
        root_group_path: harGroupPath.trim() || null,
        use_full_url: harUseFullUrl,
      });
      message.success(`成功导入 ${res.data.created_count} 个测试用例`);
      handleImportCompleted({
        source: 'har',
        createdCount: res.data.created_count,
        projectId: harProjectId || null,
        content: (
          <div>
            <p>成功创建 {res.data.created_count} 个测试用例</p>
            <p style={{ marginTop: 12 }}>你现在可以前往 API 工作台查看并调试它们。</p>
          </div>
        ),
      });
    } catch (e: any) {
      message.error(e.message);
    } finally {
      setHarImporting(false);
    }
  }

  // Postman Collection：预览
  async function handlePostmanPreview() {
    if (!postmanCollection) {
      message.warning('请先上传 Postman Collection 文件');
      return;
    }
    setPostmanLoading(true);
    setPostmanInterfaces([]);
    setPostmanSelectedKeys([]);
    setPostmanSummary(null);
    try {
      const variables: Record<string, string> = {};
      if (postmanToken.trim()) {
        variables.epToken = postmanToken.trim();
      }
      const res = await importApi.previewPostman({
        collection: postmanCollection,
        variables,
        root_group_path: postmanGroupPath.trim() || null,
      });
      const data = res.data;
      const list = data.interfaces || [];
      setPostmanInterfaces(list);
      setPostmanSelectedKeys(list.map((_, index) => index));
      setPostmanSummary({
        total: data.total,
        groups: data.groups || [],
        methods: data.methods || {},
        warnings: data.warnings || [],
        unresolved: data.unresolved_variables || [],
        uploadCount: data.upload_count || 0,
      });
      message.success(`解析到 ${data.total} 个请求，覆盖 ${data.groups?.length || 0} 个分组`);
    } catch (e: any) {
      message.error(e.message);
    } finally {
      setPostmanLoading(false);
    }
  }

  // Postman Collection：导入
  async function handlePostmanImport() {
    if (postmanSelectedKeys.length === 0) {
      message.warning('请至少选择一个接口');
      return;
    }
    if (postmanImportVariables && !postmanProjectId) {
      message.warning('写入集合变量需要先选择导入项目');
      return;
    }
    const normalizedRootGroup = postmanGroupPath.trim();
    const targetGroup = projectGroups.find((group) => group.path === normalizedRootGroup);
    if (postmanProjectId && normalizedRootGroup) {
      const total = targetGroup?.case_count || 0;
      if (total > 0) {
        const confirmed = await new Promise<boolean>((resolve) => {
          Modal.confirm({
            title: '确认覆盖现有接口',
            content: `当前项目的「${normalizedRootGroup}」分组（含子分组）已有 ${total} 个接口，导入后仅替换该分组；其他分组和其他项目不受影响。`,
            okText: '确认覆盖',
            cancelText: '取消',
            onOk: () => resolve(true),
            onCancel: () => resolve(false),
          });
        });
        if (!confirmed) return;
      }
    }
    setPostmanImporting(true);
    try {
      const selected = postmanSelectedKeys
        .map((key) => postmanInterfaces[Number(key)])
        .filter(Boolean);
      const res = await importApi.importPostman({
        selected_interfaces: selected,
        project_id: postmanProjectId,
        import_variables: postmanImportVariables,
        root_group_path: normalizedRootGroup || null,
      });
      const result = res.data;
      const replacedCount = result.replaced_count || 0;
      message.success(
        `成功导入 ${result.created_count} 个测试用例${replacedCount ? `，已覆盖「${normalizedRootGroup}」分组 ${replacedCount} 个接口` : ''}`
      );
      handleImportCompleted({
        source: 'postman',
        createdCount: result.created_count,
        projectId: postmanProjectId || null,
        content: (
          <div>
            <p>成功创建 {result.created_count} 个测试用例</p>
            {replacedCount > 0 && (
              <p>已覆盖「{normalizedRootGroup}」分组原有 {replacedCount} 个接口，其他分组未改动。</p>
            )}
            <p>写入工作区变量 {result.imported_variables} 个</p>
            {postmanSummary?.unresolved?.includes('epToken') && (
              <p style={{ color: '#b45309' }}>
                提示：epToken 仍为空，请在变量面板补充有效值后再执行请求。
              </p>
            )}
            <p style={{ marginTop: 12 }}>可前往 API 工作台查看并调试，或在列表视图批量执行。</p>
          </div>
        ),
      });
    } catch (e: any) {
      message.error(e.message);
    } finally {
      setPostmanImporting(false);
    }
  }

  // Word / Excel：预览
  async function handleDocumentPreview() {
    if (!documentFile) {
      message.warning('请先上传 Word 或 Excel 文件');
      return;
    }
    setDocumentLoading(true);
    setDocumentInterfaces([]);
    setDocumentSelectedKeys([]);
    setDocumentSummary(null);
    try {
      const res = await importApi.previewDocument({
        file: documentFile,
        base_url: documentBaseUrl.trim(),
        path_prefix: documentPathPrefix.trim(),
      });
      const data = res.data;
      const list = data.interfaces || [];
      setDocumentInterfaces(list);
      setDocumentSelectedKeys(list.map((_, index) => index));
      setDocumentSummary({
        fileType: data.file_type,
        groups: data.groups || [],
        methods: data.methods || {},
        warnings: data.warnings || [],
      });
      message.success(`解析到 ${data.total} 个接口，覆盖 ${data.groups?.length || 0} 个分组`);
    } catch (e: any) {
      message.error(e.message);
    } finally {
      setDocumentLoading(false);
    }
  }

  // Word / Excel：导入
  async function handleDocumentImport() {
    if (documentSelectedKeys.length === 0) {
      message.warning('请至少选择一个接口');
      return;
    }
    setDocumentImporting(true);
    try {
      const selected = documentSelectedKeys
        .map((key) => documentInterfaces[Number(key)])
        .filter(Boolean);
      const res = await importApi.importDocument({
        selected_interfaces: selected,
        project_id: documentProjectId,
        root_group_path: documentGroupPath.trim() || null,
      });
      message.success(`成功导入 ${res.data.created_count} 个测试用例`);
      handleImportCompleted({
        source: 'document',
        createdCount: res.data.created_count,
        projectId: documentProjectId || null,
        content: (
          <div>
            <p>成功创建 {res.data.created_count} 个测试用例</p>
            <p style={{ marginTop: 12 }}>可前往 API 工作台查看并调试，或在列表视图批量执行。</p>
          </div>
        ),
      });
    } catch (e: any) {
      message.error(e.message);
    } finally {
      setDocumentImporting(false);
    }
  }

  // 行内浅编辑回调：直接写回当前来源的原始列表
  function handleUpdatePreviewRow(
    index: number,
    patch: { title?: string; group_path?: string; url?: string }
  ) {
    if (activeTab === 'url' || activeTab === 'json') {
      setEndpoints((prev) =>
        prev.map((item, i) => (i === index ? { ...item, ...patch } : item))
      );
    } else if (activeTab === 'capture') {
      setScanEndpoints((prev) =>
        prev.map((item, i) => (i === index ? { ...item, ...patch } : item))
      );
    } else if (activeTab === 'har') {
      setHarInterfaces((prev) =>
        prev.map((item, i) => {
          if (i !== index) return item;
          const next = { ...item, ...patch };
          if (patch.title !== undefined) next.suggested_name = patch.title;
          return next;
        })
      );
    } else if (activeTab === 'postman') {
      setPostmanInterfaces((prev) =>
        prev.map((item, i) => {
          if (i !== index) return item;
          const next = { ...item, ...patch };
          if (patch.title !== undefined) {
            next.suggested_name = patch.title;
            next.name = patch.title;
          }
          return next;
        })
      );
    } else if (activeTab === 'document') {
      setDocumentInterfaces((prev) =>
        prev.map((item, i) => {
          if (i !== index) return item;
          const next = { ...item, ...patch };
          if (patch.title !== undefined) next.suggested_name = patch.title;
          return next;
        })
      );
    }
  }

  // 新建项目
  async function handleCreateProject() {
    try {
      const values = await projectForm.validateFields();
      setCreatingProject(true);
      const res = await projectApi.create(values);
      message.success('项目创建成功');
      setProjectModalOpen(false);
      projectForm.resetFields();
      const newId = res.data?.id;
      await loadProjects();
      await workspace?.refreshProjects?.();
      if (newId) {
        onProjectCreated?.(newId);
        handleSetActiveProject(newId);
      }
    } catch (e: any) {
      if (e.errorFields) return;
      message.error(e.message);
    } finally {
      setCreatingProject(false);
    }
  }

  const groupAutoOptions = useMemo(
    () =>
      projectGroups.map((group) => ({
        value: group.path,
        label: `${group.path}（${group.case_count}）`,
      })),
    [projectGroups]
  );

  // 当前来源统一预览视图数据
  const currentPreview = useMemo(() => {
    if (activeTab === 'capture') {
      return {
        hasPreviewed: scanHasResults,
        loading: scanLoading,
        importing: scanImporting,
        rows: toPreviewRows('capture', scanEndpoints, { rootGroupPath: scanGroupPath }),
        selectedKeys: scanSelectedKeys,
        onSelectedKeysChange: setScanSelectedKeys,
        onImport: handleCaptureImport,
        filteredOutCount: 0,
        warnings: [] as string[],
        unresolvedVariables: [] as string[],
        uploadCount: 0,
        fileTypeLabel: undefined as string | undefined,
      };
    }
    if (activeTab === 'har') {
      return {
        hasPreviewed: harHasResults,
        loading: harLoading,
        importing: harImporting,
        rows: toPreviewRows('har', harInterfaces, {
          useFullUrl: harUseFullUrl,
          rootGroupPath: harGroupPath,
        }),
        selectedKeys: harSelectedKeys,
        onSelectedKeysChange: setHarSelectedKeys,
        onImport: handleHarImport,
        filteredOutCount: harFilteredOutCount,
        warnings: [] as string[],
        unresolvedVariables: [] as string[],
        uploadCount: 0,
        fileTypeLabel: undefined as string | undefined,
      };
    }
    if (activeTab === 'postman') {
      return {
        hasPreviewed: Boolean(postmanSummary),
        loading: postmanLoading,
        importing: postmanImporting,
        rows: toPreviewRows('postman', postmanInterfaces, {
          rootGroupPath: postmanGroupPath,
        }),
        selectedKeys: postmanSelectedKeys,
        onSelectedKeysChange: setPostmanSelectedKeys,
        onImport: handlePostmanImport,
        filteredOutCount: 0,
        warnings: postmanSummary?.warnings ?? [],
        unresolvedVariables: postmanSummary?.unresolved ?? [],
        uploadCount: postmanSummary?.uploadCount ?? 0,
        fileTypeLabel: undefined as string | undefined,
      };
    }
    if (activeTab === 'document') {
      return {
        hasPreviewed: Boolean(documentSummary),
        loading: documentLoading,
        importing: documentImporting,
        rows: toPreviewRows('document', documentInterfaces, {
          rootGroupPath: documentGroupPath,
        }),
        selectedKeys: documentSelectedKeys,
        onSelectedKeysChange: setDocumentSelectedKeys,
        onImport: handleDocumentImport,
        filteredOutCount: 0,
        warnings: documentSummary?.warnings ?? [],
        unresolvedVariables: [] as string[],
        uploadCount: 0,
        fileTypeLabel: documentSummary?.fileType,
      };
    }
    return {
      hasPreviewed,
      loading,
      importing,
      rows: toPreviewRows(activeTab, endpoints, { rootGroupPath: openapiGroupPath }),
      selectedKeys,
      onSelectedKeysChange: setSelectedKeys,
      onImport: handleImport,
      filteredOutCount: 0,
      warnings: [] as string[],
      unresolvedVariables: [] as string[],
      uploadCount: 0,
      fileTypeLabel: undefined as string | undefined,
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [
    activeTab,
    documentGroupPath,
    documentImporting,
    documentInterfaces,
    documentLoading,
    documentSelectedKeys,
    documentSummary,
    endpoints,
    harFilteredOutCount,
    harGroupPath,
    harHasResults,
    harImporting,
    harInterfaces,
    harLoading,
    harSelectedKeys,
    harUseFullUrl,
    hasPreviewed,
    importing,
    loading,
    openapiGroupPath,
    postmanGroupPath,
    postmanImporting,
    postmanInterfaces,
    postmanLoading,
    postmanSelectedKeys,
    postmanSummary,
    scanEndpoints,
    scanGroupPath,
    scanHasResults,
    scanImporting,
    scanLoading,
    scanSelectedKeys,
    selectedKeys,
  ]);

  const projectSelectTestId =
    activeTab === 'har'
      ? 'import-har-project-select'
      : activeTab === 'url' || activeTab === 'json'
        ? 'import-openapi-project-select'
        : undefined;

  const primaryAction =
    activeTab === 'capture'
      ? {
          label: '开始扫描',
          icon: <SearchOutlined />,
          loading: scanLoading,
          disabled: false,
          onClick: handleScan,
        }
      : activeTab === 'har'
        ? {
            label: '预览解析结果',
            icon: <EyeOutlined />,
            loading: harLoading,
            disabled: !harContent,
            onClick: handleHarPreview,
          }
        : activeTab === 'postman'
          ? {
              label: '预览解析结果',
              icon: <EyeOutlined />,
              loading: postmanLoading,
              disabled: !postmanCollection,
              onClick: handlePostmanPreview,
            }
          : activeTab === 'document'
            ? {
                label: '预览解析结果',
                icon: <EyeOutlined />,
                loading: documentLoading,
                disabled: !documentFile,
                onClick: handleDocumentPreview,
              }
            : {
                label: '预览解析结果',
                icon: <EyeOutlined />,
                loading,
                disabled: false,
                onClick: handlePreview,
              };

  const renderSourceConfig = () => {
    if (activeTab === 'url') {
      return (
        <>
          <div className="imp-section">
            <div className="imp-section-label">规范地址</div>
            <div className="imp-field">
              <label className="imp-field-label" htmlFor="imp-openapi-url">
                OpenAPI / Swagger JSON URL
              </label>
              <Input
                id="imp-openapi-url"
                value={url}
                onChange={(e) => setUrl(e.target.value)}
                placeholder="http://localhost:8000/api/v1/openapi.json"
              />
              <span className="imp-field-hint">
                通常位于 <code>/api/v1/openapi.json</code> 或 <code>/v3/api-docs</code>
              </span>
            </div>
          </div>
          <div className="imp-section">
            <div className="imp-section-label">解析选项</div>
            <div className="imp-field-row">
              <div className="imp-field">
                <label className="imp-field-label" htmlFor="imp-openapi-base">
                  Base URL
                </label>
                <Input
                  id="imp-openapi-base"
                  value={baseUrl}
                  onChange={(e) => setBaseUrl(e.target.value)}
                  placeholder="http://localhost:8000"
                />
              </div>
              <div className="imp-field">
                <label className="imp-field-label" htmlFor="imp-openapi-prefix">
                  路径前缀（可选）
                </label>
                <Input
                  id="imp-openapi-prefix"
                  value={pathPrefix}
                  onChange={(e) => setPathPrefix(e.target.value)}
                  placeholder="如 /api/v1"
                />
              </div>
            </div>
          </div>
        </>
      );
    }

    if (activeTab === 'json') {
      return (
        <>
          <div className="imp-section">
            <div className="imp-section-label">
              <span>规范 JSON</span>
              <Button
                size="small"
                icon={<UploadOutlined />}
                onClick={() => jsonFileInputRef.current?.click()}
              >
                选择 .json 文件
              </Button>
              <input
                ref={jsonFileInputRef}
                type="file"
                accept=".json,application/json"
                style={{ display: 'none' }}
                onChange={(event) => {
                  const file = event.target.files?.[0];
                  if (!file) return;
                  const reader = new FileReader();
                  reader.onload = (e) => {
                    const text = String(e.target?.result || '');
                    setSpecJson(text);
                    setSpecFileName(file.name);
                    setHasPreviewed(false);
                    message.success(`已读取文件：${file.name}`);
                  };
                  reader.readAsText(file);
                  event.target.value = '';
                }}
              />
            </div>
            {specFileName && (
              <div className="imp-file-chip">
                <span className="imp-file-chip-name">
                  <FileOutlined />
                  {specFileName}
                </span>
                <Button
                  type="text"
                  size="small"
                  icon={<CloseOutlined />}
                  aria-label="清除 JSON 文件"
                  onClick={() => {
                    setSpecFileName('');
                    setSpecJson('');
                  }}
                />
              </div>
            )}
            <JsonEditor
              rows={8}
              expectedType="object"
              allowEmpty={false}
              placeholder='{"openapi": "3.0.0", "paths": {"/api/v1/users": {"get": {...}}}, ...}'
              value={specJson}
              onChange={setSpecJson}
            />
          </div>
          <div className="imp-section">
            <div className="imp-section-label">解析选项</div>
            <div className="imp-field-row">
              <div className="imp-field">
                <label className="imp-field-label" htmlFor="imp-json-base">
                  Base URL
                </label>
                <Input
                  id="imp-json-base"
                  value={baseUrl}
                  onChange={(e) => setBaseUrl(e.target.value)}
                  placeholder="http://localhost:8000"
                />
              </div>
              <div className="imp-field">
                <label className="imp-field-label" htmlFor="imp-json-prefix">
                  路径前缀（可选）
                </label>
                <Input
                  id="imp-json-prefix"
                  value={pathPrefix}
                  onChange={(e) => setPathPrefix(e.target.value)}
                  placeholder="如 /api/v1"
                />
              </div>
            </div>
          </div>
        </>
      );
    }

    if (activeTab === 'capture') {
      return (
        <div className="imp-section">
          <div className="imp-section-label">抓取范围</div>
          <div className="imp-field">
            <label className="imp-field-label" htmlFor="imp-scan-url">
              页面 URL
            </label>
            <Input
              id="imp-scan-url"
              value={scanUrl}
              onChange={(e) => setScanUrl(e.target.value)}
              placeholder="http://example.com/admin/"
            />
          </div>
          <div className="imp-field">
            <label className="imp-field-label" htmlFor="imp-scan-base">
              Base URL（接口地址前缀）
            </label>
            <Input
              id="imp-scan-base"
              value={scanBaseUrl}
              onChange={(e) => setScanBaseUrl(e.target.value)}
              placeholder="http://example.com"
            />
            <span className="imp-field-hint">用于拼接前端脚本中提取到的相对路径。</span>
          </div>
        </div>
      );
    }

    if (activeTab === 'har') {
      return (
        <>
          <div className="imp-section">
            <div className="imp-section-label">抓包文件</div>
            <div className="imp-dragger">
              <Upload.Dragger
                accept=".har"
                maxCount={1}
                showUploadList={false}
                beforeUpload={(file) => {
                  const reader = new FileReader();
                  reader.onload = (e) => {
                    try {
                      const content = JSON.parse(e.target?.result as string);
                      setHarContent(content);
                      setHarFileName(file.name);
                      setHarFileSize(file.size || 0);
                      setHarInterfaces([]);
                      setHarSelectedKeys([]);
                      setHarHasResults(false);
                      setHarFilteredOutCount(0);
                      message.success(`已加载文件：${file.name}`);
                    } catch {
                      message.error('HAR 文件解析失败，请确认是合法的 JSON 格式');
                    }
                  };
                  reader.readAsText(file);
                  return false;
                }}
              >
                <p className="ant-upload-drag-icon">
                  <InboxOutlined />
                </p>
                <p className="ant-upload-text">点击或拖拽 .har 文件至此</p>
                <p className="ant-upload-hint">支持单个 JSON 格式 HAR 文件</p>
              </Upload.Dragger>
            </div>
            {harFileName && (
              <div className="imp-file-chip">
                <span className="imp-file-chip-name">
                  <FileOutlined />
                  {harFileName}
                </span>
                <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                  <span className="imp-file-chip-meta">{formatFileSize(harFileSize)}</span>
                  <Button
                    type="text"
                    size="small"
                    icon={<CloseOutlined />}
                    aria-label="移除 HAR 文件"
                    onClick={() => {
                      setHarContent(null);
                      setHarFileName('');
                      setHarFileSize(0);
                      setHarInterfaces([]);
                      setHarSelectedKeys([]);
                      setHarHasResults(false);
                      setHarFilteredOutCount(0);
                    }}
                  />
                </span>
              </div>
            )}
          </div>
          <div className="imp-section">
            <div className="imp-section-label">解析与筛选</div>
            <div className="imp-field-row">
              <div className="imp-field">
                <label className="imp-field-label" htmlFor="imp-har-domain">
                  域名 / URL 筛选
                </label>
                <Input
                  id="imp-har-domain"
                  value={harDomainFilter}
                  onChange={(e) => setHarDomainFilter(e.target.value)}
                  placeholder="如 api.example.com"
                />
              </div>
              <div className="imp-field">
                <label className="imp-field-label" htmlFor="imp-har-method">
                  请求方法
                </label>
                <Select
                  id="imp-har-method"
                  value={harMethodFilter}
                  onChange={(v) => setHarMethodFilter(v)}
                  placeholder="全部方法"
                  allowClear
                  options={['GET', 'POST', 'PUT', 'PATCH', 'DELETE'].map((m) => ({
                    value: m,
                    label: m,
                  }))}
                />
              </div>
            </div>
            <Checkbox
              checked={harExcludeStatic}
              onChange={(e) => setHarExcludeStatic(e.target.checked)}
            >
              自动过滤静态资源与 OPTIONS 预检
            </Checkbox>
            <Checkbox
              checked={harUseFullUrl}
              onChange={(e) => setHarUseFullUrl(e.target.checked)}
            >
              保留完整 URL（含协议与域名）
            </Checkbox>
          </div>
        </>
      );
    }

    if (activeTab === 'postman') {
      return (
        <>
          <div className="imp-section">
            <div className="imp-section-label">集合文件</div>
            <div className="imp-dragger">
              <Upload.Dragger
                accept=".json"
                maxCount={1}
                showUploadList={false}
                beforeUpload={(file) => {
                  const reader = new FileReader();
                  reader.onload = (event) => {
                    try {
                      const content = JSON.parse(event.target?.result as string);
                      const schema = content?.info?.schema || '';
                      if (schema && !String(schema).includes('/collection/v2')) {
                        message.error('仅支持 Postman Collection v2.x 文件');
                        return;
                      }
                      setPostmanCollection(content);
                      setPostmanFileName(file.name);
                      setPostmanFileSize(file.size || 0);
                      setPostmanInterfaces([]);
                      setPostmanSelectedKeys([]);
                      setPostmanSummary(null);
                      message.success(`已加载集合：${file.name}`);
                    } catch {
                      message.error('Collection 文件解析失败，请确认是合法 JSON');
                    }
                  };
                  reader.readAsText(file);
                  return false;
                }}
              >
                <p className="ant-upload-drag-icon">
                  <InboxOutlined />
                </p>
                <p className="ant-upload-text">点击或拖拽 Collection JSON 至此</p>
                <p className="ant-upload-hint">支持 Postman v2.0 / v2.1，不执行脚本</p>
              </Upload.Dragger>
            </div>
            {postmanFileName && (
              <div className="imp-file-chip">
                <span className="imp-file-chip-name">
                  <FileOutlined />
                  {postmanFileName}
                </span>
                <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                  <span className="imp-file-chip-meta">{formatFileSize(postmanFileSize)}</span>
                  <Button
                    type="text"
                    size="small"
                    icon={<CloseOutlined />}
                    aria-label="移除 Collection 文件"
                    onClick={() => {
                      setPostmanCollection(null);
                      setPostmanFileName('');
                      setPostmanFileSize(0);
                      setPostmanInterfaces([]);
                      setPostmanSelectedKeys([]);
                      setPostmanSummary(null);
                    }}
                  />
                </span>
              </div>
            )}
          </div>
          <div className="imp-section">
            <div className="imp-section-label">集合变量</div>
            <div className="imp-field">
              <label className="imp-field-label" htmlFor="imp-postman-token">
                epToken（可选）
              </label>
              <Input.Password
                id="imp-postman-token"
                value={postmanToken}
                onChange={(event) => setPostmanToken(event.target.value)}
                placeholder="集合中的令牌变量，留空则导入后补全"
              />
            </div>
            <Checkbox
              checked={postmanImportVariables}
              onChange={(event) => setPostmanImportVariables(event.target.checked)}
            >
              将集合变量写入所选项目（不覆盖同名变量）
            </Checkbox>
          </div>
        </>
      );
    }

    // document
    return (
      <>
        <div className="imp-section">
          <div className="imp-section-label">文档文件</div>
          <div className="imp-dragger">
            <Upload.Dragger
              accept=".docx,.xlsx"
              maxCount={1}
              showUploadList={false}
              beforeUpload={(file) => {
                const extension = file.name.split('.').pop()?.toLowerCase();
                if (!['docx', 'xlsx'].includes(extension || '')) {
                  message.error('仅支持 .docx 和 .xlsx 文件');
                  return Upload.LIST_IGNORE;
                }
                setDocumentFile(file);
                setDocumentFileName(file.name);
                setDocumentFileSize(file.size || 0);
                setDocumentInterfaces([]);
                setDocumentSelectedKeys([]);
                setDocumentSummary(null);
                message.success(`已加载文档：${file.name}`);
                return false;
              }}
            >
              <p className="ant-upload-drag-icon">
                <FileTextOutlined />
              </p>
              <p className="ant-upload-text">点击或拖拽 .docx / .xlsx 至此</p>
              <p className="ant-upload-hint">最大 10 MB；旧版 .doc / .xls 请先另存</p>
            </Upload.Dragger>
          </div>
          {documentFileName && (
            <div className="imp-file-chip">
              <span className="imp-file-chip-name">
                <FileTextOutlined />
                {documentFileName}
              </span>
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                <span className="imp-file-chip-meta">{formatFileSize(documentFileSize)}</span>
                <Button
                  type="text"
                  size="small"
                  icon={<CloseOutlined />}
                  aria-label="移除文档"
                  onClick={() => {
                    setDocumentFile(null);
                    setDocumentFileName('');
                    setDocumentFileSize(0);
                    setDocumentInterfaces([]);
                    setDocumentSelectedKeys([]);
                    setDocumentSummary(null);
                  }}
                />
              </span>
            </div>
          )}
        </div>
        <div className="imp-section">
          <div className="imp-section-label">解析选项</div>
          <div className="imp-field-row">
            <div className="imp-field">
              <label className="imp-field-label" htmlFor="imp-doc-base">
                Base URL（可选）
              </label>
              <Input
                id="imp-doc-base"
                value={documentBaseUrl}
                onChange={(event) => setDocumentBaseUrl(event.target.value)}
                placeholder="http://localhost:8000"
              />
            </div>
            <div className="imp-field">
              <label className="imp-field-label" htmlFor="imp-doc-prefix">
                路径前缀（可选）
              </label>
              <Input
                id="imp-doc-prefix"
                value={documentPathPrefix}
                onChange={(event) => setDocumentPathPrefix(event.target.value)}
                placeholder="/api/v1"
              />
            </div>
          </div>
        </div>
      </>
    );
  };

  const content = (
    <div
      className={`imp-shell ${embedded ? 'imp-shell--embedded' : 'imp-shell--standalone'}`}
      data-testid="imp-studio-shell"
    >
      <header className="imp-header">
        <div className="imp-header-main">
          <div className="imp-title-row">
            <h1 className="imp-title">接口导入</h1>
            <p className="imp-subtitle">
              从 OpenAPI、页面抓取、HAR、Postman 或 Word / Excel 解析接口并预览导入
            </p>
          </div>
        </div>

        {embedded && onNavigateToWorkbench && (
          <Button onClick={onNavigateToWorkbench} data-testid="wb-import-back-btn">
            返回调试工作台
          </Button>
        )}

        <div className="imp-header-tabs">
          <Tabs
            activeKey={activeTab}
            onChange={(key) => setActiveTab(key as ImportSourceKey)}
            items={IMPORT_SOURCES.map((source) => ({
              key: source.key,
              label: source.label,
            }))}
          />
        </div>
      </header>

      <div className="imp-grid">
        <section className="imp-config-card" aria-label="导入源配置">
          <div className="imp-config-body">
            {renderSourceConfig()}

            <div className="imp-section">
              <div className="imp-section-label">导入目标</div>
              <div className="imp-field">
                <label className="imp-field-label">
                  目标项目{activeTab === 'capture' ? '（必选）' : '（可选）'}
                </label>
                <div style={{ display: 'flex', gap: 8 }}>
                  <Select
                    allowClear={activeTab !== 'capture'}
                    value={activeProjectId}
                    onChange={handleSetActiveProject}
                    placeholder="选择导入到的项目"
                    showSearch
                    optionFilterProp="label"
                    style={{ flex: 1 }}
                    data-testid={projectSelectTestId}
                    options={projects.map((p) => ({ value: p.id, label: p.name }))}
                  />
                  <Button
                    icon={<PlusOutlined />}
                    onClick={() => setProjectModalOpen(true)}
                    aria-label="新建项目"
                  />
                </div>
              </div>

              <div className="imp-field">
                <label className="imp-field-label" htmlFor="imp-target-group">
                  根分组（可选）
                </label>
                <AutoComplete
                  id="imp-target-group"
                  allowClear
                  value={activeGroupPath}
                  onChange={handleSetActiveGroup}
                  options={groupAutoOptions}
                  placeholder="选择已有分组或输入新路径"
                  filterOption={(input, option) =>
                    String(option?.value || '')
                      .toLowerCase()
                      .includes(input.toLowerCase())
                  }
                />
              </div>

              {activeTab === 'postman' && postmanProjectId && postmanGroupPath.trim() && (
                <div className="imp-warning-note">
                  导入后仅覆盖当前项目的「{postmanGroupPath.trim()}」分组及子分组，其他分组不受影响。
                </div>
              )}
              {activeTab === 'postman' && postmanProjectId && !postmanGroupPath.trim() && (
                <div className="imp-info-note">
                  未填写根分组时仅新增接口，不会覆盖或删除任何已有接口。
                </div>
              )}
            </div>
          </div>

          <div className="imp-config-footer">
            <Button
              type="primary"
              size="large"
              icon={primaryAction.icon}
              loading={primaryAction.loading}
              disabled={primaryAction.disabled}
              onClick={() => void primaryAction.onClick()}
            >
              {primaryAction.label}
            </Button>
          </div>
        </section>

        <ImportPreviewPanel
          key={activeTab}
          source={activeTab}
          hasPreviewed={currentPreview.hasPreviewed}
          loading={currentPreview.loading}
          importing={currentPreview.importing}
          rows={currentPreview.rows}
          selectedKeys={currentPreview.selectedKeys}
          onSelectedKeysChange={currentPreview.onSelectedKeysChange}
          onImport={() => void currentPreview.onImport()}
          onUpdateRow={handleUpdatePreviewRow}
          existingSignatures={existingSignatures}
          targetProjectName={activeProjectName}
          targetGroupPath={activeGroupPath.trim() || undefined}
          filteredOutCount={currentPreview.filteredOutCount}
          warnings={currentPreview.warnings}
          unresolvedVariables={currentPreview.unresolvedVariables}
          uploadCount={currentPreview.uploadCount}
          fileTypeLabel={currentPreview.fileTypeLabel}
        />
      </div>

      <Modal
        title="新建项目"
        open={projectModalOpen}
        onOk={() => void handleCreateProject()}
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
            <Input placeholder="如：http://localhost:8000" />
          </Form.Item>
          <Form.Item name="description" label="项目描述">
            <Input.TextArea rows={3} placeholder="项目描述（可选）" />
          </Form.Item>
        </Form>
      </Modal>
    </div>
  );

  if (embedded) {
    return (
      <div className="wb-import-view" data-testid="wb-import-view">
        {content}
      </div>
    );
  }
  return content;
}
