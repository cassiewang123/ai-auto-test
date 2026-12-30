export type ImportSourceKey =
  | 'url'
  | 'json'
  | 'capture'
  | 'har'
  | 'postman'
  | 'document';

export interface ImportSourceMeta {
  key: ImportSourceKey;
  label: string;
  headline: string;
  summary: string;
  steps: Array<{ title: string; text: string }>;
  extracts: string;
}

export const IMPORT_SOURCES: ImportSourceMeta[] = [
  {
    key: 'url',
    label: '从 URL 导入',
    headline: '拉取 OpenAPI / Swagger 文档',
    summary:
      '输入可访问的 openapi.json 地址，解析路径、参数、请求体示例与 2xx 响应断言。',
    steps: [
      {
        title: '填写地址与前缀',
        text: '填写文档 JSON 地址，以及导入后请求使用的 Base URL；需要裁剪范围时填写路径前缀。',
      },
      {
        title: '勾选并按需微调',
        text: '预览后可按方法、分组筛选，展开任意行直接修改标题、分组或 URL，再仅导入勾选项。',
      },
    ],
    extracts: '方法、路径参数 {{id}}、Query、JSON Schema 示例 Body、状态码断言',
  },
  {
    key: 'json',
    label: '粘贴 JSON',
    headline: '直接粘贴或载入 OpenAPI JSON',
    summary:
      '适用于内网隔离、需要本地修改规范或直接导入导出的 swagger.json / openapi.json 文件。',
    steps: [
      {
        title: '粘贴文本或选择 .json',
        text: '可直接在编辑器中粘贴 JSON，或点击上方按钮读取本地 .json 文件。',
      },
      {
        title: '核对目标与重复项',
        text: '选择目标项目后会自动比对已有接口的「方法 + 路径」，支持一键排除已存在项。',
      },
    ],
    extracts: '与 URL 导入一致；同时保留分组标签并支持挂载到指定根分组',
  },
  {
    key: 'capture',
    label: '页面抓取',
    headline: '从前端页面脚本提取接口路径',
    summary:
      '扫描目标页面引用的 JS 资源，识别 axios / fetch / request 调用的接口并自动按路径分段分组。',
    steps: [
      {
        title: '输入页面与 Base URL',
        text: '页面 URL 用于读取前端脚本，Base URL 用于拼接最终调试地址；目标项目必选。',
      },
      {
        title: '预览去噪后勾选导入',
        text: '静态资源与 UI 配置词条会自动过滤，导入前可展开行补全或调整标题与分组。',
      },
    ],
    extracts: 'HTTP 方法、完整 URL、来源脚本文件名与建议分组',
  },
  {
    key: 'har',
    label: 'HAR 抓包导入',
    headline: '解析浏览器导出的 .har 抓包记录',
    summary:
      '在 DevTools Network 面板右键「Save all as HAR with content」导出，导入时自动去除 Cookie 与 Content-Length。',
    steps: [
      {
        title: '默认排除静态噪声',
        text: '自动跳过 OPTIONS 预检、图片、字体、样式、脚本与 data/blob URL，并在预览顶部显示已过滤数量。',
      },
      {
        title: '选择路径或完整 URL',
        text: '默认仅保留路径便于跨环境切换；勾选「保留完整 URL」可直接带入域名与协议。',
      },
    ],
    extracts: '去重后请求（同方法+路径保留最后一次）、Headers、Query、Body、响应状态码断言',
  },
  {
    key: 'postman',
    label: 'Postman Collection',
    headline: '导入 Postman Collection v2.0 / v2.1',
    summary:
      '保留原文件夹层级与 {{变量}} 模板，不执行集合脚本；可选写入项目工作区变量且不覆盖同名变量。',
    steps: [
      {
        title: '安全覆盖范围',
        text: '指定导入分组时，仅替换该项目的对应分组及子分组；留空则仅新增，不影响任何现有接口。',
      },
      {
        title: '检查变量与上传项',
        text: '预览区会集中列出缺失的 {{变量}} 和需要手动补传文件的请求，便于导入后收尾。',
      },
    ],
    extracts: '文件夹层级、Headers、Query、Body、集合变量与文件上传标记',
  },
  {
    key: 'document',
    label: 'Word / Excel',
    headline: '解析 .docx / .xlsx 接口清单',
    summary:
      'Excel 首行需含「请求方法、请求URL」；Word 支持同款表头，或正文中的「POST /path」格式。',
    steps: [
      {
        title: '检查文件大小与格式',
        text: '仅支持新版 .docx 与 .xlsx（最大 10 MB）；旧版 .doc / .xls 请先另存为新格式。',
      },
      {
        title: '补全 Base URL 与分组',
        text: '文档仅含相对路径时会用 Base URL 拼接，并支持在右侧预览表内直接修订标题和分组。',
      },
    ],
    extracts: '方法、URL、分组、来源章节/工作表、请求体及期望状态码',
  },
];

export const IMPORT_SOURCE_MAP: Record<ImportSourceKey, ImportSourceMeta> =
  IMPORT_SOURCES.reduce(
    (acc, item) => {
      acc[item.key] = item;
      return acc;
    },
    {} as Record<ImportSourceKey, ImportSourceMeta>
  );

export const IMPORT_METHOD_COLOR: Record<string, string> = {
  GET: '#047857',
  POST: '#b45309',
  PUT: '#1d4ed8',
  PATCH: '#0f766e',
  DELETE: '#b91c1c',
};

export interface PreviewEndpointRow {
  index: number;
  method: string;
  title: string;
  url: string;
  secondaryUrl?: string;
  groupPath: string;
  headers?: Record<string, any>;
  params?: Record<string, any>;
  body?: any;
  assertions?: any[];
  responseStatus?: number;
  variables?: string[];
  hasUpload?: boolean;
  sourceInfo?: string;
  raw: Record<string, any>;
}

/** 归一化接口路径，用于与目标项目现有接口做「方法 + 路径」重复比对。 */
export function normalizePathSignature(method: string | undefined, rawUrl: string | undefined): string {
  const m = String(method || 'GET').toUpperCase();
  const input = String(rawUrl || '').trim();
  if (!input) return `${m} `;
  let path = input.split('?')[0].split('#')[0];
  path = path.replace(/^https?:\/\/[^/]+/i, '');
  path = path.replace(/\{\{[^}]+\}\}/g, '');
  if (!path.startsWith('/')) path = `/${path}`;
  path = path.replace(/\/+/g, '/').replace(/\/$/, '') || '/';
  return `${m} ${path.toLowerCase()}`;
}

export function formatFileSize(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 B';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export function applyGroupPrefixPreview(
  groupPath: string | null | undefined,
  rootGroupPath: string | null | undefined
): string {
  const root = String(rootGroupPath || '').trim().replace(/^\/+|\/+$/g, '');
  const current = String(groupPath || '').trim().replace(/^\/+|\/+$/g, '');
  if (!root) return current;
  if (!current) return root;
  if (current === root || current.startsWith(`${root}/`)) return current;
  return `${root}/${current}`;
}

export function toPreviewRows(
  source: ImportSourceKey,
  items: any[],
  options?: { useFullUrl?: boolean; rootGroupPath?: string }
): PreviewEndpointRow[] {
  const useFullUrl = Boolean(options?.useFullUrl);
  const rootGroupPath = options?.rootGroupPath;
  return items.map((item, index) => {
    const method = String(item.method || 'GET').toUpperCase();
    const rawGroup = item.group_path || '';
    const groupPath = applyGroupPrefixPreview(rawGroup, rootGroupPath);

    if (source === 'har') {
      const displayUrl =
        item.url || (useFullUrl ? item.full_url : item.path) || item.full_url || '';
      return {
        index,
        method,
        title: item.suggested_name || item.title || item.path || '未命名接口',
        url: displayUrl,
        secondaryUrl: item.full_url && item.full_url !== displayUrl ? item.full_url : undefined,
        groupPath,
        headers: item.headers,
        params: item.params,
        body: item.body,
        responseStatus: item.response_status,
        raw: item,
      };
    }

    if (source === 'postman') {
      return {
        index,
        method,
        title: item.suggested_name || item.name || item.path || '未命名接口',
        url: item.url || item.full_url || item.path || '',
        groupPath,
        headers: item.headers,
        params: item.params,
        body: item.body,
        variables: item.variables,
        hasUpload: Boolean(item.has_upload),
        raw: item,
      };
    }

    if (source === 'document') {
      return {
        index,
        method,
        title: item.suggested_name || item.title || `${method} ${item.url || ''}`,
        url: item.url || item.path || '',
        groupPath,
        headers: item.headers,
        params: item.params,
        body: item.body,
        sourceInfo: item.source,
        raw: item,
      };
    }

    if (source === 'capture') {
      return {
        index,
        method,
        title: item.title || `${method} ${item.url || ''}`,
        url: item.url || '',
        groupPath,
        headers: item.headers,
        params: item.params,
        body: item.body,
        sourceInfo: item.source_file,
        raw: item,
      };
    }

    // url / json (OpenAPI)
    return {
      index,
      method,
      title: item.title || `${method} ${item.url || ''}`,
      url: item.url || '',
      groupPath,
      headers: item.headers,
      params: item.params,
      body: item.body,
      assertions: item.assertions,
      raw: item,
    };
  });
}
