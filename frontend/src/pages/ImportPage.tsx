import { useContext, useEffect, useRef, useState, type Key, type ReactNode } from 'react';
import { QueryClientContext } from '@tanstack/react-query';
import {
  Card,
  Input,
  Button,
  Space,
  message,
  Table,
  Tag,
  Tabs,
  Modal,
  Alert,
  Spin,
  Empty,
  Row,
  Col,
  Statistic,
  Select,
  Form,
  Upload,
  Checkbox,
} from 'antd';
import {
  ImportOutlined,
  EyeOutlined,
  ThunderboltOutlined,
  SearchOutlined,
  PlusOutlined,
  InboxOutlined,
  FileTextOutlined,
} from '@ant-design/icons';
import { useNavigate } from 'react-router-dom';
import { importApi, captureApi, projectApi, apiGroupApi } from '../services/api';
import type { ImportedEndpoint, CapturedEndpoint } from '../services/api';
import type { Project, ProjectCreate } from '../types';
import { useOptionalWorkspace } from '../contexts/WorkspaceContext';
import { workbenchQueryKeys } from '../features/api-workbench/hooks/useApiTreeQuery';
import JsonEditor from '../components/JsonEditor';
import { parseJsonText } from '../utils/json';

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

const methodColor: Record<string, string> = {
  GET: 'green', POST: 'orange', PUT: 'blue', PATCH: 'purple', DELETE: 'red',
};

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

  const [activeTab, setActiveTab] = useState('url');
  const [url, setUrl] = useState('http://localhost:8000/api/v1/openapi.json');
  const [baseUrl, setBaseUrl] = useState('http://localhost:8000');
  const [pathPrefix, setPathPrefix] = useState('');
  const [openapiProjectId, setOpenapiProjectId] = useState<string | undefined>(
    resolvedDefaultProjectId
  );
  const [specJson, setSpecJson] = useState('');
  const [loading, setLoading] = useState(false);
  const [importing, setImporting] = useState(false);
  const [endpoints, setEndpoints] = useState<ImportedEndpoint[]>([]);
  const [selectedKeys, setSelectedKeys] = useState<Key[]>([]);
  const [hasPreviewed, setHasPreviewed] = useState(false);

  // 页面抓取相关状态
  const [scanUrl, setScanUrl] = useState('http://robin.ep.local:30080/swgd-imap-operation-ui/');
  const [scanBaseUrl, setScanBaseUrl] = useState('http://robin.ep.local:30080');
  const [scanProjectId, setScanProjectId] = useState<string | undefined>(
    resolvedDefaultProjectId
  );
  const [scanLoading, setScanLoading] = useState(false);
  const [scanImporting, setScanImporting] = useState(false);
  const [scanEndpoints, setScanEndpoints] = useState<CapturedEndpoint[]>([]);
  const [scanSelectedKeys, setScanSelectedKeys] = useState<Key[]>([]);
  const [scanHasResults, setScanHasResults] = useState(false);

  // HAR 抓包导入相关状态
  const [harContent, setHarContent] = useState<any>(null);
  const [harFileName, setHarFileName] = useState('');
  const [harDomainFilter, setHarDomainFilter] = useState('');
  const [harMethodFilter, setHarMethodFilter] = useState<string | undefined>(undefined);
  const [harProjectId, setHarProjectId] = useState<string | undefined>(
    resolvedDefaultProjectId
  );
  const [harLoading, setHarLoading] = useState(false);
  const [harImporting, setHarImporting] = useState(false);
  const [harInterfaces, setHarInterfaces] = useState<any[]>([]);
  const [harSelectedKeys, setHarSelectedKeys] = useState<Key[]>([]);
  const [harHasResults, setHarHasResults] = useState(false);

  // Postman Collection 导入相关状态
  const [postmanCollection, setPostmanCollection] = useState<any>(null);
  const [postmanFileName, setPostmanFileName] = useState('');
  const [postmanToken, setPostmanToken] = useState('');
  const [postmanProjectId, setPostmanProjectId] = useState<string | undefined>(
    resolvedDefaultProjectId
  );
  // 导入到分组（可选）：作为根分组，Postman 文件夹层级保留在其下
  const [postmanGroupPath, setPostmanGroupPath] = useState<string | undefined>(undefined);
  const [postmanGroups, setPostmanGroups] = useState<Array<{ path: string; case_count: number }>>([]);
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

  // Word / Excel 文档导入相关状态
  const [documentFile, setDocumentFile] = useState<File | null>(null);
  const [documentFileName, setDocumentFileName] = useState('');
  const [documentBaseUrl, setDocumentBaseUrl] = useState('http://localhost:8000');
  const [documentPathPrefix, setDocumentPathPrefix] = useState('');
  const [documentProjectId, setDocumentProjectId] = useState<string | undefined>(
    resolvedDefaultProjectId
  );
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

  // 项目相关
  const [projects, setProjects] = useState<Project[]>([]);
  const [projectModalOpen, setProjectModalOpen] = useState(false);
  const [creatingProject, setCreatingProject] = useState(false);
  const [projectForm] = Form.useForm<ProjectCreate>();

  async function loadProjects() {
    try {
      const res = await projectApi.listAll();
      setProjects(res.data || []);
    } catch (e: any) {
      message.error(e.message);
    }
  }

  useEffect(() => {
    loadProjects();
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
      setPostmanGroupPath(undefined);
    }
    setDocumentProjectId((prev) =>
      shouldSync(prev) ? resolvedDefaultProjectId : prev
    );
  }, [resolvedDefaultProjectId]);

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

  // 分组选项：随所选项目刷新
  useEffect(() => {
    apiGroupApi
      .list(postmanProjectId ? { project_id: postmanProjectId } : {})
      .then((res) => setPostmanGroups(res.groups || []))
      .catch(() => {
        // 分组加载失败不阻断导入，用户仍可用 Postman 原分组
      });
  }, [postmanProjectId]);

  async function handlePreview() {
    setLoading(true);
    setEndpoints([]);
    setSelectedKeys([]);
    setHasPreviewed(false);
    try {
      const data: any = { base_url: baseUrl, path_prefix: pathPrefix };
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
        setEndpoints(res.data.endpoints || []);
        setSelectedKeys(res.data.endpoints.map((_, i) => i));
        setHasPreviewed(true);
        message.success(`解析到 ${res.data.total} 个接口`);
      }
    } catch (e: any) {
      message.error(e.message);
    } finally {
      setLoading(false);
    }
  }

  async function handleImport() {
    if (selectedKeys.length === 0) {
      message.warning('请至少选择一个接口');
      return;
    }
    setImporting(true);
    try {
      const data: any = {
        base_url: baseUrl,
        path_prefix: pathPrefix,
        preview_only: false,
        project_id: openapiProjectId || undefined,
      };
      if (activeTab === 'url') {
        data.url = url.trim();
      } else {
        data.spec = parseJsonText(specJson, 'OpenAPI JSON', {
          allowEmpty: false,
          expectedType: 'object',
        });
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
              <p>共解析 {res.data.total} 个接口</p>
              <p>成功创建 {res.data.created} 个测试用例</p>
              <p style={{ marginTop: 16 }}>
                你现在可以前往 API 工作台查看并调试它们。
              </p>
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
        base_url: scanBaseUrl || undefined,
      });
      if (res.data.error) {
        message.error(res.data.error);
      } else {
        setScanEndpoints(res.data.endpoints || []);
        setScanSelectedKeys((res.data.endpoints || []).map((_, i) => i));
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
      const selected = scanSelectedKeys.map((k) => scanEndpoints[k as number]);
      const res = await captureApi.import({
        project_id: scanProjectId,
        base_url: scanBaseUrl || undefined,
        endpoints: selected,
      });
      message.success(`成功导入 ${res.data.created} 个接口`);
      handleImportCompleted({
        source: 'capture',
        createdCount: res.data.created,
        projectId: scanProjectId || null,
        content: (
          <div>
            <p>共解析 {res.data.total} 个接口</p>
            <p>成功创建 {res.data.created} 个测试用例</p>
            <p style={{ marginTop: 16 }}>
              你现在可以前往 API 工作台查看并调试它们。
            </p>
          </div>
        ),
      });
    } catch (e: any) {
      message.error(e.message);
    } finally {
      setScanImporting(false);
    }
  }

  // HAR 抓包：预览解析
  async function handleHarPreview() {
    if (!harContent) {
      message.warning('请先上传 HAR 文件');
      return;
    }
    setHarLoading(true);
    setHarInterfaces([]);
    setHarSelectedKeys([]);
    setHarHasResults(false);
    try {
      const res = await importApi.previewHar({
        har_content: harContent,
        domain_filter: harDomainFilter || undefined,
        method_filter: harMethodFilter || undefined,
      });
      if (res.data.error) {
        message.error(res.data.error);
      } else {
        setHarInterfaces(res.data.interfaces || []);
        setHarSelectedKeys((res.data.interfaces || []).map((_, i) => i));
        setHarHasResults(true);
        message.success(`解析到 ${res.data.total} 个接口`);
      }
    } catch (e: any) {
      message.error(e.message);
    } finally {
      setHarLoading(false);
    }
  }

  // HAR 抓包：导入选中的接口
  async function handleHarImport() {
    if (harSelectedKeys.length === 0) {
      message.warning('请至少选择一个接口');
      return;
    }
    setHarImporting(true);
    try {
      // 传入选中的接口完整对象（后端需要完整字段来创建用例）
      const selected = harSelectedKeys.map((k) => harInterfaces[k as number]);
      const res = await importApi.importHar({
        selected_interfaces: selected,
        project_id: harProjectId || undefined,
      });
      message.success(`成功导入 ${res.data.created_count} 个测试用例`);
      handleImportCompleted({
        source: 'har',
        createdCount: res.data.created_count,
        projectId: harProjectId || null,
        content: (
          <div>
            <p>成功创建 {res.data.created_count} 个测试用例</p>
            <p style={{ marginTop: 16 }}>
              你现在可以前往 API 工作台查看并调试它们。
            </p>
          </div>
        ),
      });
    } catch (e: any) {
      message.error(e.message);
    } finally {
      setHarImporting(false);
    }
  }

  // Postman Collection：预览解析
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
        root_group_path: postmanGroupPath || null,
      });
      const data = res.data;
      setPostmanInterfaces(data.interfaces || []);
      setPostmanSelectedKeys((data.interfaces || []).map((_, index) => index));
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

  // Postman Collection：导入选中请求
  async function handlePostmanImport() {
    if (postmanSelectedKeys.length === 0) {
      message.warning('请至少选择一个接口');
      return;
    }
    if (postmanImportVariables && !postmanProjectId) {
      message.warning('写入集合变量需要先选择导入项目');
      return;
    }
    const targetGroup = postmanGroups.find((group) => group.path === postmanGroupPath);
    if (postmanProjectId && postmanGroupPath) {
      try {
        const total = targetGroup?.case_count || 0;
        if (total > 0) {
          const confirmed = await new Promise<boolean>((resolve) => {
            Modal.confirm({
              title: '确认覆盖现有接口',
              content: `当前项目的「${postmanGroupPath}」分组（含子分组）已有 ${total} 个接口，导入后仅替换该分组；其他分组和其他项目不受影响。`,
              okText: '确认覆盖',
              cancelText: '取消',
              onOk: () => resolve(true),
              onCancel: () => resolve(false),
            });
          });
          if (!confirmed) return;
        }
      } catch (e: any) {
        message.error(e.message);
        return;
      }
    }
    setPostmanImporting(true);
    try {
      const selected = postmanSelectedKeys.map((key) => postmanInterfaces[key as number]);
      const res = await importApi.importPostman({
        selected_interfaces: selected,
        project_id: postmanProjectId,
        import_variables: postmanImportVariables,
        root_group_path: postmanGroupPath || null,
      });
      const result = res.data;
      const replacedCount = result.replaced_count || 0;
      message.success(
        `成功导入 ${result.created_count} 个测试用例${replacedCount ? `，已覆盖「${postmanGroupPath}」分组 ${replacedCount} 个接口` : ''}`
      );
      handleImportCompleted({
        source: 'postman',
        createdCount: result.created_count,
        projectId: postmanProjectId || null,
        content: (
          <div>
            <p>成功创建 {result.created_count} 个测试用例</p>
            {replacedCount > 0 && (
              <p>已覆盖「{postmanGroupPath}」分组原有 {replacedCount} 个接口，其他分组未改动。</p>
            )}
            <p>写入工作区变量 {result.imported_variables} 个</p>
            {postmanSummary?.unresolved?.includes('epToken') && (
              <p style={{ color: '#d97706' }}>
                提示：epToken 仍为空，请在变量管理中补充有效值后再执行请求。
              </p>
            )}
            <p style={{ marginTop: 16 }}>
              可前往 API 工作台查看并调试，或在列表视图批量执行。
            </p>
          </div>
        ),
      });
    } catch (e: any) {
      message.error(e.message);
    } finally {
      setPostmanImporting(false);
    }
  }

  // Word / Excel：预览解析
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
      setDocumentInterfaces(data.interfaces || []);
      setDocumentSelectedKeys((data.interfaces || []).map((_, index) => index));
      setDocumentSummary({
        fileType: data.file_type,
        groups: data.groups || [],
        methods: data.methods || {},
        warnings: data.warnings || [],
      });
      message.success(
        `解析到 ${data.total} 个接口，覆盖 ${data.groups?.length || 0} 个分组`
      );
    } catch (e: any) {
      message.error(e.message);
    } finally {
      setDocumentLoading(false);
    }
  }

  // Word / Excel：导入选中接口
  async function handleDocumentImport() {
    if (documentSelectedKeys.length === 0) {
      message.warning('请至少选择一个接口');
      return;
    }
    setDocumentImporting(true);
    try {
      const selected = documentSelectedKeys.map(
        (key) => documentInterfaces[key as number]
      );
      const res = await importApi.importDocument({
        selected_interfaces: selected,
        project_id: documentProjectId,
      });
      message.success(`成功导入 ${res.data.created_count} 个测试用例`);
      handleImportCompleted({
        source: 'document',
        createdCount: res.data.created_count,
        projectId: documentProjectId || null,
        content: (
          <div>
            <p>成功创建 {res.data.created_count} 个测试用例</p>
            <p style={{ marginTop: 16 }}>
              可前往 API 工作台查看并调试，或在列表视图批量执行。
            </p>
          </div>
        ),
      });
    } catch (e: any) {
      message.error(e.message);
    } finally {
      setDocumentImporting(false);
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
        if (activeTab === 'url' || activeTab === 'json') {
          setOpenapiProjectId(newId);
        } else if (activeTab === 'capture') {
          setScanProjectId(newId);
        } else if (activeTab === 'har') {
          setHarProjectId(newId);
        } else if (activeTab === 'postman') {
          setPostmanProjectId(newId);
          setPostmanGroupPath(undefined);
        } else if (activeTab === 'document') {
          setDocumentProjectId(newId);
        }
      }
    } catch (e: any) {
      if (e.errorFields) return;
      message.error(e.message);
    } finally {
      setCreatingProject(false);
    }
  }

  // 统计信息
  const methodStats = endpoints.reduce((acc, ep) => {
    acc[ep.method] = (acc[ep.method] || 0) + 1;
    return acc;
  }, {} as Record<string, number>);

  const content = (
    <div>
      <Card
        title={
          <Space>
            <ImportOutlined />
            <span>接口导入</span>
            <span style={{ color: '#6b7280', fontSize: 13, fontWeight: 400 }}>
              从 OpenAPI/Swagger、页面抓取、HAR、Postman、Word 或 Excel 自动解析接口并生成测试用例
            </span>
          </Space>
        }
        extra={
          embedded && onNavigateToWorkbench ? (
            <Button onClick={onNavigateToWorkbench} data-testid="wb-import-back-btn">
              返回调试工作台
            </Button>
          ) : undefined
        }
      >
        <Tabs
          activeKey={activeTab}
          onChange={setActiveTab}
          items={[
            {
              key: 'url',
              label: '从 URL 导入',
              children: (
                <div>
                  <Alert
                    type="info"
                    showIcon
                    style={{ marginBottom: 16 }}
                    title="输入 OpenAPI/Swagger 文档的 JSON URL，系统将自动解析所有接口"
                    description={
                      <span>
                        当前项目的 API 文档地址通常是：
                        <code style={{ background: '#f3f4f6', padding: '2px 6px', borderRadius: 4 }}>
                          http://localhost:8000/api/v1/openapi.json
                        </code>
                      </span>
                    }
                  />
                  <Space style={{ width: '100%', marginBottom: 16 }} size="middle">
                    <Input
                      placeholder="OpenAPI JSON URL"
                      value={url}
                      onChange={(e) => setUrl(e.target.value)}
                      style={{ width: 500 }}
                    />
                  </Space>
                </div>
              ),
            },
            {
              key: 'json',
              label: '粘贴 JSON',
              children: (
                <div>
                  <Alert
                    type="info"
                    showIcon
                    style={{ marginBottom: 16 }}
                    title="直接粘贴 OpenAPI/Swagger 的 JSON 内容"
                  />
                  <JsonEditor
                    rows={10}
                    expectedType="object"
                    allowEmpty={false}
                    placeholder='{"openapi": "3.0.0", "paths": {"/api/v1/users": {"get": {...}}}, ...}'
                    value={specJson}
                    onChange={setSpecJson}
                  />
                </div>
              ),
            },
            {
              key: 'capture',
              label: '页面抓取',
              children: (
                <div>
                  <Alert
                    type="info"
                    showIcon
                    style={{ marginBottom: 16 }}
                    title="输入页面地址，系统将扫描页面并提取其中的 API 接口"
                    description="适用于抓取前端页面（如后台管理系统）中调用的所有接口。"
                  />
                  <Row gutter={16}>
                    <Col xs={24} md={12}>
                      <label style={{ fontWeight: 600, display: 'block', marginBottom: 4 }}>
                        页面 URL
                      </label>
                      <Input
                        value={scanUrl}
                        onChange={(e) => setScanUrl(e.target.value)}
                        placeholder="http://robin.ep.local:30080/swgd-imap-operation-ui/"
                      />
                    </Col>
                    <Col xs={24} md={12}>
                      <label style={{ fontWeight: 600, display: 'block', marginBottom: 4 }}>
                        Base URL（接口地址前缀）
                      </label>
                      <Input
                        value={scanBaseUrl}
                        onChange={(e) => setScanBaseUrl(e.target.value)}
                        placeholder="http://robin.ep.local:30080"
                      />
                    </Col>
                  </Row>
                  <Row gutter={16} style={{ marginTop: 16 }}>
                    <Col xs={24} md={16}>
                      <label style={{ fontWeight: 600, display: 'block', marginBottom: 4 }}>
                        导入到项目
                      </label>
                      <div style={{ display: 'flex', gap: 8 }}>
                        <Select
                          value={scanProjectId}
                          onChange={(v) => setScanProjectId(v)}
                          placeholder="选择要导入到的项目"
                          showSearch
                          optionFilterProp="label"
                          style={{ flex: 1 }}
                          options={projects.map((p) => ({ value: p.id, label: p.name }))}
                        />
                        <Button icon={<PlusOutlined />} onClick={() => setProjectModalOpen(true)}>
                          新建项目
                        </Button>
                      </div>
                    </Col>
                    <Col
                      xs={24}
                      md={8}
                      style={{ display: 'flex', alignItems: 'flex-end' }}
                    >
                      <Button
                        type="primary"
                        icon={<SearchOutlined />}
                        loading={scanLoading}
                        onClick={handleScan}
                        size="large"
                      >
                        开始扫描
                      </Button>
                    </Col>
                  </Row>
                </div>
              ),
            },
            {
              key: 'har',
              label: 'HAR 抓包导入',
              children: (
                <div>
                  <Alert
                    type="info"
                    showIcon
                    style={{ marginBottom: 16 }}
                    title="上传浏览器导出的 HAR 抓包文件，系统将解析其中的接口请求"
                    description="在浏览器 DevTools 的 Network 面板中，右键选择「Save all as HAR with content」导出 .har 文件。"
                  />
                  <Upload.Dragger
                    accept=".har"
                    maxCount={1}
                    beforeUpload={(file) => {
                      const reader = new FileReader();
                      reader.onload = (e) => {
                        try {
                          const content = JSON.parse(e.target?.result as string);
                          setHarContent(content);
                          setHarFileName(file.name);
                          // 重置之前的预览结果
                          setHarInterfaces([]);
                          setHarSelectedKeys([]);
                          setHarHasResults(false);
                          message.success(`已加载文件：${file.name}`);
                        } catch {
                          message.error('HAR 文件解析失败，请确认是合法的 JSON 格式');
                        }
                      };
                      reader.readAsText(file);
                      return false; // 阻止自动上传
                    }}
                  >
                    <p className="ant-upload-drag-icon">
                      <InboxOutlined />
                    </p>
                    <p className="ant-upload-text">点击或拖拽 HAR 文件到此区域上传</p>
                    <p className="ant-upload-hint">支持单个 .har 文件，文件需为 JSON 格式</p>
                  </Upload.Dragger>
                  {harFileName && (
                    <div style={{ marginTop: 8, color: '#6b7280' }}>
                      已加载文件：<Tag color="blue">{harFileName}</Tag>
                    </div>
                  )}
                  <Row gutter={16} style={{ marginTop: 16 }}>
                    <Col xs={24} sm={12} md={6}>
                      <label style={{ fontWeight: 600, display: 'block', marginBottom: 4 }}>
                        域名/URL 筛选（可选）
                      </label>
                      <Input
                        value={harDomainFilter}
                        onChange={(e) => setHarDomainFilter(e.target.value)}
                        placeholder="如 example.com（仅保留包含该串的接口）"
                      />
                    </Col>
                    <Col xs={24} sm={12} md={5}>
                      <label style={{ fontWeight: 600, display: 'block', marginBottom: 4 }}>
                        请求方法筛选（可选）
                      </label>
                      <Select
                        value={harMethodFilter}
                        onChange={(v) => setHarMethodFilter(v)}
                        placeholder="如 GET（仅保留该方法的接口）"
                        allowClear
                        style={{ width: '100%' }}
                        options={['GET', 'POST', 'PUT', 'PATCH', 'DELETE'].map((m) => ({
                          value: m,
                          label: m,
                        }))}
                      />
                    </Col>
                    <Col xs={24} sm={12} md={7}>
                      <label style={{ fontWeight: 600, display: 'block', marginBottom: 4 }}>
                        导入到项目（可选）
                      </label>
                      <div style={{ display: 'flex', gap: 8 }}>
                        <Select
                          allowClear
                          value={harProjectId}
                          onChange={(v) => setHarProjectId(v)}
                          placeholder="选择导入到的项目"
                          showSearch
                          optionFilterProp="label"
                          style={{ flex: 1 }}
                          data-testid="import-har-project-select"
                          options={projects.map((p) => ({ value: p.id, label: p.name }))}
                        />
                        <Button
                          icon={<PlusOutlined />}
                          onClick={() => setProjectModalOpen(true)}
                          aria-label="新建项目"
                        />
                      </div>
                    </Col>
                    <Col
                      xs={24}
                      md={6}
                      style={{ display: 'flex', alignItems: 'flex-end' }}
                    >
                      <Button
                        type="primary"
                        icon={<EyeOutlined />}
                        loading={harLoading}
                        onClick={handleHarPreview}
                        size="large"
                        disabled={!harContent}
                      >
                        预览解析结果
                      </Button>
                    </Col>
                  </Row>
                </div>
              ),
            },
            {
              key: 'postman',
              label: 'Postman Collection',
              children: (
                <div>
                  <Alert
                    type="info"
                    showIcon
                    style={{ marginBottom: 16 }}
                    title="上传 Postman Collection v2.x 文件，系统将按文件夹导入请求并保留 {{变量}} 模板"
                    description="建议同时上传/填写 Postman 环境中的 epToken、contentHost 等变量，执行时由工作区变量渲染。集合中的文件上传请求需要导入后手动选择文件。"
                  />
                  <Upload.Dragger
                    accept=".json"
                    maxCount={1}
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
                    <p className="ant-upload-text">点击或拖拽 Postman Collection JSON 到此处</p>
                    <p className="ant-upload-hint">支持 Postman Collection v2.0 / v2.1，不执行脚本</p>
                  </Upload.Dragger>
                  {postmanFileName && (
                    <div style={{ marginTop: 8, color: '#6b7280' }}>
                      已加载文件：<Tag color="blue">{postmanFileName}</Tag>
                    </div>
                  )}
                  <Row gutter={16} style={{ marginTop: 16 }}>
                    <Col xs={24} md={6}>
                      <label style={{ fontWeight: 600, display: 'block', marginBottom: 4 }}>
                        导入到项目（可选）
                      </label>
                      <div style={{ display: 'flex', gap: 8 }}>
                        <Select
                          allowClear
                          value={postmanProjectId}
                          onChange={(value) => {
                            setPostmanProjectId(value);
                            // 项目变化后分组选项随之刷新，清空旧分组避免跨项目误用
                            setPostmanGroupPath(undefined);
                          }}
                          placeholder="选择导入到的项目"
                          showSearch
                          optionFilterProp="label"
                          style={{ flex: 1 }}
                          options={projects.map((project) => ({
                            value: project.id,
                            label: project.name,
                          }))}
                        />
                        <Button
                          icon={<PlusOutlined />}
                          onClick={() => setProjectModalOpen(true)}
                        >
                          新建项目
                        </Button>
                      </div>
                    </Col>
                    <Col xs={24} md={6}>
                      <label style={{ fontWeight: 600, display: 'block', marginBottom: 4 }}>
                        导入到分组（可选）
                      </label>
                      <Select
                        allowClear
                        value={postmanGroupPath}
                        onChange={(value) => setPostmanGroupPath(value)}
                        placeholder="例如：swgd-imap-content"
                        showSearch
                        optionFilterProp="label"
                        style={{ width: '100%' }}
                        options={postmanGroups.map((group) => ({
                          value: group.path,
                          label: `${group.path}（${group.case_count}）`,
                        }))}
                      />
                    </Col>
                    <Col xs={24} md={6}>
                      <label style={{ fontWeight: 600, display: 'block', marginBottom: 4 }}>
                        epToken（可选）
                      </label>
                      <Input.Password
                        value={postmanToken}
                        onChange={(event) => setPostmanToken(event.target.value)}
                        placeholder="集合变量中的令牌，留空则导入后补充"
                      />
                    </Col>
                    <Col
                      xs={24}
                      md={6}
                      style={{ display: 'flex', alignItems: 'flex-end' }}
                    >
                      <Button
                        type="primary"
                        icon={<EyeOutlined />}
                        loading={postmanLoading}
                        onClick={handlePostmanPreview}
                        size="large"
                        disabled={!postmanCollection}
                      >
                        预览解析结果
                      </Button>
                    </Col>
                  </Row>
                  <Checkbox
                    style={{ marginTop: 12 }}
                    checked={postmanImportVariables}
                    onChange={(event) => setPostmanImportVariables(event.target.checked)}
                  >
                    将集合变量写入所选项目的工作区变量（同名变量不覆盖）
                  </Checkbox>
                  {postmanProjectId && postmanGroupPath && (
                    <Alert
                      type="warning"
                      showIcon
                      style={{ marginTop: 12 }}
                      message={`仅覆盖当前项目的「${postmanGroupPath}」分组及其子分组，其他分组和其他项目不受影响。`}
                    />
                  )}
                  {postmanProjectId && !postmanGroupPath && (
                    <Alert
                      type="info"
                      showIcon
                      style={{ marginTop: 12 }}
                      message="未选择导入分组，本次只新增接口，不会覆盖或删除任何已有接口。"
                    />
                  )}
                </div>
              ),
            },
            {
              key: 'document',
              label: (
                <Space size={6}>
                  <FileTextOutlined />
                  <span>Word / Excel</span>
                </Space>
              ),
              children: (
                <div>
                  <Alert
                    type="info"
                    showIcon
                    style={{ marginBottom: 16 }}
                    title="上传 Word（.docx）或 Excel（.xlsx），自动提取接口并生成可勾选的测试用例"
                    description="Excel 首行需包含“请求方法、请求URL”；Word 支持同样表头，或正文中的“POST /path”以及“请求方法 + 请求URL”格式。"
                  />
                  <Upload.Dragger
                    accept=".docx,.xlsx"
                    maxCount={1}
                    beforeUpload={(file) => {
                      const extension = file.name.split('.').pop()?.toLowerCase();
                      if (!['docx', 'xlsx'].includes(extension || '')) {
                        message.error('仅支持 .docx 和 .xlsx 文件');
                        return Upload.LIST_IGNORE;
                      }
                      setDocumentFile(file);
                      setDocumentFileName(file.name);
                      setDocumentInterfaces([]);
                      setDocumentSelectedKeys([]);
                      setDocumentSummary(null);
                      message.success(`已加载文档：${file.name}`);
                      return false;
                    }}
                    onRemove={() => {
                      setDocumentFile(null);
                      setDocumentFileName('');
                      setDocumentInterfaces([]);
                      setDocumentSelectedKeys([]);
                      setDocumentSummary(null);
                    }}
                  >
                    <p className="ant-upload-drag-icon">
                      <FileTextOutlined />
                    </p>
                    <p className="ant-upload-text">点击或拖拽 Word / Excel 文档到此处</p>
                    <p className="ant-upload-hint">
                      支持单个 .docx / .xlsx，最大 10 MB；旧版 .doc / .xls 请先另存为新格式
                    </p>
                  </Upload.Dragger>
                  {documentFileName && (
                    <div style={{ marginTop: 8, color: '#6b7280' }}>
                      已加载文件：<Tag color="blue">{documentFileName}</Tag>
                    </div>
                  )}
                  <Row gutter={16} style={{ marginTop: 16 }}>
                    <Col xs={24} md={7}>
                      <label style={{ fontWeight: 600, display: 'block', marginBottom: 4 }}>
                        Base URL（可选）
                      </label>
                      <Input
                        value={documentBaseUrl}
                        onChange={(event) => setDocumentBaseUrl(event.target.value)}
                        placeholder="http://localhost:8000"
                      />
                    </Col>
                    <Col xs={24} md={5}>
                      <label style={{ fontWeight: 600, display: 'block', marginBottom: 4 }}>
                        路径前缀（可选）
                      </label>
                      <Input
                        value={documentPathPrefix}
                        onChange={(event) => setDocumentPathPrefix(event.target.value)}
                        placeholder="/api/v1"
                      />
                    </Col>
                    <Col xs={24} md={6}>
                      <label style={{ fontWeight: 600, display: 'block', marginBottom: 4 }}>
                        导入到项目（可选）
                      </label>
                      <div style={{ display: 'flex', gap: 8 }}>
                        <Select
                          allowClear
                          value={documentProjectId}
                          onChange={(value) => setDocumentProjectId(value)}
                          placeholder="选择导入到的项目"
                          showSearch
                          optionFilterProp="label"
                          style={{ flex: 1 }}
                          options={projects.map((project) => ({
                            value: project.id,
                            label: project.name,
                          }))}
                        />
                        <Button
                          icon={<PlusOutlined />}
                          onClick={() => setProjectModalOpen(true)}
                        />
                      </div>
                    </Col>
                    <Col
                      xs={24}
                      md={6}
                      style={{ display: 'flex', alignItems: 'flex-end' }}
                    >
                      <Button
                        type="primary"
                        icon={<EyeOutlined />}
                        loading={documentLoading}
                        onClick={handleDocumentPreview}
                        size="large"
                        disabled={!documentFile}
                      >
                        预览解析结果
                      </Button>
                    </Col>
                  </Row>
                </div>
              ),
            },
          ]}
        />

        {/* 通用配置：仅 OpenAPI 导入使用 */}
        {(activeTab === 'url' || activeTab === 'json') && (
          <Row gutter={16} style={{ marginBottom: 16, marginTop: 16 }}>
            <Col xs={24} sm={12} md={6}>
              <label style={{ fontWeight: 600, display: 'block', marginBottom: 4 }}>
                Base URL（请求地址前缀）
              </label>
              <Input
                value={baseUrl}
                onChange={(e) => setBaseUrl(e.target.value)}
                placeholder="http://localhost:8000"
              />
            </Col>
            <Col xs={24} sm={12} md={5}>
              <label style={{ fontWeight: 600, display: 'block', marginBottom: 4 }}>
                路径前缀筛选（可选）
              </label>
              <Input
                value={pathPrefix}
                onChange={(e) => setPathPrefix(e.target.value)}
                placeholder="如 /api/v1（仅导入此前缀的接口）"
              />
            </Col>
            <Col xs={24} sm={12} md={7}>
              <label style={{ fontWeight: 600, display: 'block', marginBottom: 4 }}>
                导入到项目（可选）
              </label>
              <div style={{ display: 'flex', gap: 8 }}>
                <Select
                  allowClear
                  value={openapiProjectId}
                  onChange={(v) => setOpenapiProjectId(v)}
                  placeholder="选择导入到的项目"
                  showSearch
                  optionFilterProp="label"
                  style={{ flex: 1 }}
                  data-testid="import-openapi-project-select"
                  options={projects.map((p) => ({ value: p.id, label: p.name }))}
                />
                <Button
                  icon={<PlusOutlined />}
                  onClick={() => setProjectModalOpen(true)}
                  aria-label="新建项目"
                />
              </div>
            </Col>
            <Col
              xs={24}
              md={6}
              style={{ display: 'flex', alignItems: 'flex-end' }}
            >
              <Space>
                <Button
                  type="primary"
                  icon={<EyeOutlined />}
                  loading={loading}
                  onClick={handlePreview}
                  size="large"
                >
                  预览解析结果
                </Button>
              </Space>
            </Col>
          </Row>
        )}
      </Card>

      {/* OpenAPI 预览结果 */}
      {(activeTab === 'url' || activeTab === 'json') && loading && (
        <Card style={{ marginTop: 16, textAlign: 'center' }}>
          <Spin size="large" description="正在解析 OpenAPI 文档..." />
        </Card>
      )}

      {(activeTab === 'url' || activeTab === 'json') && hasPreviewed && !loading && (
        <Card
          style={{ marginTop: 16 }}
          title={
            <Space>
              <span>解析结果</span>
              <Tag color="blue">{endpoints.length} 个接口</Tag>
              <span style={{ color: '#6b7280', fontWeight: 400 }}>
                已选择 {selectedKeys.length} 个
              </span>
            </Space>
          }
          extra={
            <Button
              type="primary"
              icon={<ThunderboltOutlined />}
              loading={importing}
              onClick={handleImport}
              size="large"
              disabled={selectedKeys.length === 0}
            >
              导入选中的 {selectedKeys.length} 个接口
            </Button>
          }
        >
          {endpoints.length === 0 ? (
            <Empty description="未解析到任何接口，请检查 URL 或 JSON 内容" />
          ) : (
            <>
              {/* 方法统计 */}
              <Row gutter={16} style={{ marginBottom: 16 }}>
                {Object.entries(methodStats).map(([method, count]) => (
                  <Col xs={12} sm={8} md={6} lg={4} key={method}>
                    <Card size="small">
                      <Statistic
                        title={
                          <Tag color={methodColor[method] || 'default'}>{method}</Tag>
                        }
                        value={count}
                      />
                    </Card>
                  </Col>
                ))}
              </Row>

              <Table
                dataSource={endpoints.map((ep, idx) => ({ ...ep, key: idx }))}
                rowSelection={{
                  selectedRowKeys: selectedKeys,
                  onChange: setSelectedKeys,
                }}
                pagination={{ pageSize: 50, showTotal: (t) => `共 ${t} 条` }}
                columns={[
                  {
                    title: '方法',
                    dataIndex: 'method',
                    width: 70,
                    render: (m: string) => <Tag color={methodColor[m] || 'default'}>{m}</Tag>,
                  },
                  { title: '标题', dataIndex: 'title', ellipsis: true },
                  { title: 'URL', dataIndex: 'url', ellipsis: true },
                  { title: '分组', dataIndex: 'group_path', width: 140,
                    render: (v: string) => <Tag>{v}</Tag> },
                  {
                    title: 'Body',
                    dataIndex: 'body',
                    width: 60,
                    render: (v: any) => (v ? <Tag color="cyan">有</Tag> : '-'),
                  },
                  {
                    title: '断言',
                    dataIndex: 'assertions',
                    width: 60,
                    render: (v: any[]) => v?.length || 0,
                  },
                  {
                    title: '标记',
                    dataIndex: 'markers',
                    width: 120,
                    render: (markers: string[]) =>
                      (markers || []).map((m) => <Tag key={m} color="blue">{m}</Tag>),
                  },
                ]}
              />
            </>
          )}
        </Card>
      )}

      {/* 页面抓取结果 */}
      {activeTab === 'capture' && scanLoading && (
        <Card style={{ marginTop: 16, textAlign: 'center' }}>
          <Spin size="large" description="正在扫描页面..." />
        </Card>
      )}

      {activeTab === 'capture' && scanHasResults && !scanLoading && (
        <Card
          style={{ marginTop: 16 }}
          title={
            <Space>
              <span>扫描结果</span>
              <Tag color="blue">{scanEndpoints.length} 个接口</Tag>
              <span style={{ color: '#6b7280', fontWeight: 400 }}>
                已选择 {scanSelectedKeys.length} 个
              </span>
            </Space>
          }
          extra={
            <Button
              type="primary"
              icon={<ThunderboltOutlined />}
              loading={scanImporting}
              onClick={handleCaptureImport}
              size="large"
              disabled={scanSelectedKeys.length === 0}
            >
              导入选中的 {scanSelectedKeys.length} 个接口
            </Button>
          }
        >
          {scanEndpoints.length === 0 ? (
            <Empty description="未扫描到任何接口，请检查页面 URL" />
          ) : (
            <Table
              dataSource={scanEndpoints.map((ep, idx) => ({ ...ep, key: idx }))}
              rowSelection={{
                selectedRowKeys: scanSelectedKeys,
                onChange: setScanSelectedKeys,
              }}
              pagination={{ pageSize: 50, showTotal: (t) => `共 ${t} 条` }}
              columns={[
                {
                  title: '方法',
                  dataIndex: 'method',
                  width: 80,
                  render: (m: string) => <Tag color={methodColor[m] || 'default'}>{m}</Tag>,
                },
                { title: 'URL', dataIndex: 'url', ellipsis: true },
                { title: '标题', dataIndex: 'title', ellipsis: true },
                {
                  title: '分组',
                  dataIndex: 'group_path',
                  width: 140,
                  render: (v: string) => (v ? <Tag>{v}</Tag> : '-'),
                },
                {
                  title: '来源文件',
                  dataIndex: 'source_file',
                  ellipsis: true,
                  render: (v: string) => v || '-',
                },
              ]}
            />
          )}
        </Card>
      )}

      {/* HAR 抓包预览结果 */}
      {activeTab === 'har' && harLoading && (
        <Card style={{ marginTop: 16, textAlign: 'center' }}>
          <Spin size="large" description="正在解析 HAR 文件..." />
        </Card>
      )}

      {activeTab === 'har' && harHasResults && !harLoading && (
        <Card
          style={{ marginTop: 16 }}
          title={
            <Space>
              <span>解析结果</span>
              <Tag color="blue">{harInterfaces.length} 个接口</Tag>
              <span style={{ color: '#6b7280', fontWeight: 400 }}>
                已选择 {harSelectedKeys.length} 个
              </span>
            </Space>
          }
          extra={
            <Button
              type="primary"
              icon={<ThunderboltOutlined />}
              loading={harImporting}
              onClick={handleHarImport}
              size="large"
              disabled={harSelectedKeys.length === 0}
            >
              导入选中的 {harSelectedKeys.length} 个接口
            </Button>
          }
        >
          {harInterfaces.length === 0 ? (
            <Empty description="未解析到任何接口，请检查 HAR 文件内容" />
          ) : (
            <Table
              dataSource={harInterfaces.map((iface, idx) => ({ ...iface, key: idx }))}
              rowSelection={{
                selectedRowKeys: harSelectedKeys,
                onChange: setHarSelectedKeys,
              }}
              pagination={{ pageSize: 50, showTotal: (t) => `共 ${t} 条` }}
              columns={[
                {
                  title: '方法',
                  dataIndex: 'method',
                  width: 80,
                  render: (m: string) => <Tag color={methodColor[m] || 'default'}>{m}</Tag>,
                },
                { title: '名称', dataIndex: 'suggested_name', width: 160, ellipsis: true },
                { title: '路径', dataIndex: 'path', ellipsis: true },
                { title: '完整 URL', dataIndex: 'full_url', ellipsis: true },
                {
                  title: '状态码',
                  dataIndex: 'response_status',
                  width: 80,
                  render: (v: number) =>
                    v ? <Tag color={v < 400 ? 'green' : 'red'}>{v}</Tag> : '-',
                },
                {
                  title: 'Body',
                  dataIndex: 'body',
                  width: 60,
                  render: (v: any) => (v ? <Tag color="cyan">有</Tag> : '-'),
                },
              ]}
            />
          )}
        </Card>
      )}

      {/* Postman Collection 预览结果 */}
      {activeTab === 'postman' && postmanLoading && (
        <Card style={{ marginTop: 16, textAlign: 'center' }}>
          <Spin size="large" description="正在解析 Postman Collection..." />
        </Card>
      )}

      {activeTab === 'postman' && postmanSummary && !postmanLoading && (
        <>
          {postmanSummary.unresolved.length > 0 && (
            <Alert
              style={{ marginTop: 16 }}
              type="warning"
              showIcon
              title={`有 ${postmanSummary.unresolved.length} 个变量在集合中为空`}
              description={
                <span>
                  未解析变量：{postmanSummary.unresolved.map((name) => (
                    <Tag key={name}>{name}</Tag>
                  ))}
                  导入后可在「变量管理」中补充，执行时会自动渲染。
                </span>
              }
            />
          )}
          {postmanSummary.warnings.length > 0 && (
            <Alert
              style={{ marginTop: 16 }}
              type="warning"
              showIcon
              title={`有 ${postmanSummary.warnings.length} 条解析提示`}
              description={postmanSummary.warnings.join('；')}
            />
          )}
          {postmanSummary.uploadCount > 0 && (
            <Alert
              style={{ marginTop: 16 }}
              type="info"
              showIcon
              title={`包含 ${postmanSummary.uploadCount} 个文件上传请求`}
              description="导入后请在用例中补充上传文件路径，否则执行时会因缺少文件而失败。"
            />
          )}
          <Card
            style={{ marginTop: 16 }}
            title={
              <Space wrap>
                <span>解析结果</span>
                <Tag color="blue">{postmanInterfaces.length} 个请求</Tag>
                <Tag>{postmanSummary.groups.length} 个分组</Tag>
                <span style={{ color: '#6b7280', fontWeight: 400 }}>
                  已选择 {postmanSelectedKeys.length} 个
                </span>
              </Space>
            }
            extra={
              <Button
                type="primary"
                icon={<ThunderboltOutlined />}
                loading={postmanImporting}
                onClick={handlePostmanImport}
                size="large"
                disabled={postmanSelectedKeys.length === 0}
              >
                导入选中的 {postmanSelectedKeys.length} 个接口
              </Button>
            }
          >
            {postmanInterfaces.length === 0 ? (
              <Empty description="未解析到任何请求，请检查 Collection 内容" />
            ) : (
              <>
                <Row gutter={16} style={{ marginBottom: 16 }}>
                  {Object.entries(postmanSummary.methods).map(([method, count]) => (
                    <Col xs={12} sm={8} md={6} lg={4} key={method}>
                      <Card size="small">
                        <Statistic
                          title={<Tag color={methodColor[method] || 'default'}>{method}</Tag>}
                          value={count}
                        />
                      </Card>
                    </Col>
                  ))}
                </Row>
                <Table
                  dataSource={postmanInterfaces.map((iface, idx) => ({ ...iface, key: idx }))}
                  rowSelection={{
                    selectedRowKeys: postmanSelectedKeys,
                    onChange: setPostmanSelectedKeys,
                  }}
                  pagination={{ pageSize: 50, showTotal: (t) => `共 ${t} 条` }}
                  scroll={{ x: 1100 }}
                  columns={[
                    {
                      title: '方法',
                      dataIndex: 'method',
                      width: 80,
                      render: (method: string) => (
                        <Tag color={methodColor[method] || 'default'}>{method}</Tag>
                      ),
                    },
                    { title: '名称', dataIndex: 'suggested_name', width: 200, ellipsis: true },
                    { title: 'URL', dataIndex: 'url', ellipsis: true },
                    {
                      title: '分组',
                      dataIndex: 'group_path',
                      width: 200,
                      ellipsis: true,
                      render: (value: string) => (value ? <Tag>{value}</Tag> : '-'),
                    },
                    {
                      title: '变量',
                      dataIndex: 'variables',
                      width: 120,
                      render: (variables: string[]) =>
                        variables?.length ? (
                          <Tag color="orange">{variables.length} 个待补充</Tag>
                        ) : (
                          <Tag color="green">已齐备</Tag>
                        ),
                    },
                    {
                      title: 'Body',
                      dataIndex: 'body',
                      width: 70,
                      render: (value: any) => (value ? <Tag color="cyan">有</Tag> : '-'),
                    },
                    {
                      title: '上传',
                      dataIndex: 'has_upload',
                      width: 70,
                      render: (value: boolean) => (value ? <Tag color="gold">需文件</Tag> : '-'),
                    },
                  ]}
                />
              </>
            )}
          </Card>
        </>
      )}

      {/* Word / Excel 文档预览结果 */}
      {activeTab === 'document' && documentLoading && (
        <Card style={{ marginTop: 16, textAlign: 'center' }}>
          <Spin size="large" description="正在解析 Word / Excel 文档..." />
        </Card>
      )}

      {activeTab === 'document' && documentSummary && !documentLoading && (
        <>
          {documentSummary.warnings.length > 0 && (
            <Alert
              style={{ marginTop: 16 }}
              type="warning"
              showIcon
              title={`有 ${documentSummary.warnings.length} 条解析提示`}
              description={documentSummary.warnings.join('；')}
            />
          )}
          <Card
            style={{ marginTop: 16 }}
            title={
              <Space wrap>
                <span>解析结果</span>
                <Tag color="blue">{documentInterfaces.length} 个接口</Tag>
                <Tag>{documentSummary.groups.length} 个分组</Tag>
                <Tag color="cyan">{documentSummary.fileType.toUpperCase()}</Tag>
                <span style={{ color: '#6b7280', fontWeight: 400 }}>
                  已选择 {documentSelectedKeys.length} 个
                </span>
              </Space>
            }
            extra={
              <Button
                type="primary"
                icon={<ThunderboltOutlined />}
                loading={documentImporting}
                onClick={handleDocumentImport}
                size="large"
                disabled={documentSelectedKeys.length === 0}
              >
                导入选中的 {documentSelectedKeys.length} 个接口
              </Button>
            }
          >
            {documentInterfaces.length === 0 ? (
              <Empty description="未解析到接口，请检查文档表头或正文格式" />
            ) : (
              <>
                <Row gutter={16} style={{ marginBottom: 16 }}>
                  {Object.entries(documentSummary.methods).map(([method, count]) => (
                    <Col xs={12} sm={8} md={6} lg={4} key={method}>
                      <Card size="small">
                        <Statistic
                          title={<Tag color={methodColor[method] || 'default'}>{method}</Tag>}
                          value={count}
                        />
                      </Card>
                    </Col>
                  ))}
                </Row>
                <Table
                  dataSource={documentInterfaces.map((iface, index) => ({
                    ...iface,
                    key: index,
                  }))}
                  rowSelection={{
                    selectedRowKeys: documentSelectedKeys,
                    onChange: setDocumentSelectedKeys,
                  }}
                  pagination={{ pageSize: 50, showTotal: (total) => `共 ${total} 条` }}
                  scroll={{ x: 1050 }}
                  columns={[
                    {
                      title: '方法',
                      dataIndex: 'method',
                      width: 80,
                      render: (method: string) => (
                        <Tag color={methodColor[method] || 'default'}>{method}</Tag>
                      ),
                    },
                    {
                      title: '名称',
                      dataIndex: 'suggested_name',
                      width: 200,
                      ellipsis: true,
                    },
                    { title: 'URL', dataIndex: 'url', ellipsis: true },
                    {
                      title: '分组',
                      dataIndex: 'group_path',
                      width: 180,
                      ellipsis: true,
                      render: (value: string) => (value ? <Tag>{value}</Tag> : '-'),
                    },
                    {
                      title: '来源',
                      dataIndex: 'source',
                      width: 160,
                      ellipsis: true,
                    },
                    {
                      title: 'Body',
                      dataIndex: 'body',
                      width: 70,
                      render: (value: any) => (value ? <Tag color="cyan">有</Tag> : '-'),
                    },
                  ]}
                />
              </>
            )}
          </Card>
        </>
      )}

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
