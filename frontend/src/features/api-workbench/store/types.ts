import type { CaseAuthState, CaseBodyMode, CaseFileLike, CaseRawLanguage } from '../../../utils/caseRequestBody';
import type { ExecutionResultData, PreRequest } from '../../../services/api';

export type WorkbenchSubView = 'debug' | 'doc' | 'cases' | 'mock' | 'history';
export type SplitDirection = 'vertical' | 'horizontal';
export type SidebarMode = 'tree' | 'history' | 'batch';
export type UtilityPanelKey = 'variables' | 'code' | 'ai' | null;

export type RequestTabSection =
  | 'params'
  | 'path'
  | 'headers'
  | 'body'
  | 'auth'
  | 'variables'
  | 'cookies'
  | 'hooks'
  | 'extract'
  | 'assertions'
  | 'settings';

export interface SessionCookieItem {
  name: string;
  value: string;
  path?: string;
  domain?: string;
}

export type ResponseTabSection =
  | 'body'
  | 'headers'
  | 'cookies'
  | 'assertions'
  | 'extract'
  | 'actual'
  | 'console';

export interface KeyValueDraftRow {
  id: string;
  key: string;
  value: string;
  enabled: boolean;
  description?: string;
}

export interface FormDataFieldRow {
  id: string;
  key: string;
  value: string;
  fieldType: 'text' | 'file';
  enabled: boolean;
  description?: string;
  /** 本地新选文件（不持久化） */
  file?: File;
  /** 后端已保存的文件元数据 */
  savedFile?: CaseFileLike;
}

export interface AssertionDraftRow {
  id: string;
  assertion_type: string;
  expression: string;
  operator: string;
  expected_text: string;
  priority: string;
}

export interface ExtractRuleDraftRow {
  id: string;
  name: string;
  source: 'json_path' | 'regex' | 'header';
  expression: string;
}

export interface PreRequestDraft extends PreRequest {
  id: string;
  enabled: boolean;
}

export interface RequestDraft {
  title: string;
  method: string;
  url: string;
  group_path: string;
  description: string;
  markers: string[];
  color_tag: string | null;
  headers: KeyValueDraftRow[];
  params: KeyValueDraftRow[];
  pathParams: Record<string, string>;
  pageVariables: KeyValueDraftRow[];
  bodyMode: CaseBodyMode;
  rawLanguage: CaseRawLanguage;
  body: string;
  formBody: string;
  formFiles: FormDataFieldRow[];
  graphqlQuery: string;
  graphqlVariables: string;
  auth: CaseAuthState;
  preRequests: PreRequestDraft[];
  preScript: string;
  postScript: string;
  extractRules: ExtractRuleDraftRow[];
  assertions: AssertionDraftRow[];
  timeout: number;
  retryCount: number;
  retryInterval: number;
}

export interface TitleEditOwner {
  caseId: string;
  source: 'inline' | 'tree';
}

export interface WorkbenchTab {
  id: string;
  kind: 'case' | 'draft';
  caseId?: string;
  title: string;
  method: string;
  isPreview: boolean;
  isDirty: boolean;
  activeSubView: WorkbenchSubView;
  activeRequestTab: RequestTabSection;
  activeResponseTab: ResponseTabSection;
  updatedAt?: string;
}

export interface TabRuntimeState {
  loading: boolean;
  abortController?: AbortController;
  lastResult: ExecutionResultData | null;
  previousResult: ExecutionResultData | null;
  diffOpen: boolean;
}

export type VariableMapEntry = {
  value: string;
  sourceLabel: string;
  referenceable: boolean;
  note?: string;
};
