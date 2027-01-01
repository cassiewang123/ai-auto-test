import { lazy } from 'react';
import { Navigate, type RouteObject } from 'react-router-dom';
import AppLayout from './components/AppLayout';
import RequireAdminRoute from './components/RequireAdminRoute';

const DashboardPage = lazy(() => import('./pages/DashboardPage'));
const QuickTestPage = lazy(() => import('./pages/QuickTestPage'));
const ApiListPage = lazy(() => import('./pages/ApiListPage'));
const ApiAssetsPage = lazy(() => import('./pages/ApiAssetsPage'));
const ApiWorkbenchPage = lazy(() => import('./pages/ApiWorkbenchPage'));
const ImportPage = lazy(() => import('./pages/ImportPage'));
const ProjectsPage = lazy(() => import('./pages/ProjectsPage'));
const EnvironmentsPage = lazy(() => import('./pages/EnvironmentsPage'));
const GlobalVariablesPage = lazy(() => import('./pages/GlobalVariablesPage'));
const TestCasesPage = lazy(() => import('./pages/TestCasesPage'));
const TestPlansPage = lazy(() => import('./pages/TestPlansPage'));
const ReportsPage = lazy(() => import('./pages/ReportsPage'));
const CoveragePage = lazy(() => import('./pages/CoveragePage'));
const ApiCaseGenerationPage = lazy(
  () => import('./pages/ApiCaseGenerationPage')
);
const ApiCaseManagementPage = lazy(
  () => import('./pages/ApiCaseManagementPage')
);
const ScheduledTasksPage = lazy(() => import('./pages/ScheduledTasksPage'));
const MockServicePage = lazy(() => import('./pages/MockServicePage'));
const ContractsPage = lazy(() => import('./pages/ContractsPage'));
const WorkflowsPage = lazy(() => import('./pages/WorkflowsPage'));
const HistoryPage = lazy(() => import('./pages/HistoryPage'));
const AIPage = lazy(() => import('./pages/AIPage'));
const UiTestCasesPage = lazy(() => import('./pages/UiTestCasesPage'));
const UiTestSuitesPage = lazy(() => import('./pages/UiTestSuitesPage'));
const StepLibraryPage = lazy(() => import('./pages/StepLibraryPage'));
const UiElementsPage = lazy(() => import('./pages/UiElementsPage'));
const UiTestRecordsPage = lazy(() => import('./pages/UiTestRecordsPage'));
const UiTestLogsPage = lazy(() => import('./pages/UiTestLogsPage'));
const PerformanceTestPage = lazy(() => import('./pages/PerformanceTestPage'));
const PerformanceReportPage = lazy(() => import('./pages/PerformanceReportPage'));
const PerfDashboardPage = lazy(() => import('./pages/PerfDashboardPage'));
const LoginPage = lazy(() => import('./pages/LoginPage'));
const UsersPage = lazy(() => import('./pages/UsersPage'));
const RolesPage = lazy(() => import('./pages/RolesPage'));
const ApiTokensPage = lazy(() => import('./pages/ApiTokensPage'));
const CiCdPage = lazy(() => import('./pages/CiCdPage'));
const TestDataPage = lazy(() => import('./pages/TestDataPage'));
const AutoTestPage = lazy(() => import('./pages/AutoTestPage'));
const NotificationsPage = lazy(() => import('./pages/NotificationsPage'));
const DefectPatternsPage = lazy(() => import('./pages/DefectPatternsPage'));
const BusinessRulesPage = lazy(() => import('./pages/BusinessRulesPage'));
const InterfaceKnowledgePage = lazy(() => import('./pages/InterfaceKnowledgePage'));
const JobsPage = lazy(() => import('./pages/JobsPage'));
const AuditLogsPage = lazy(() => import('./pages/AuditLogsPage'));
const AiOpsPage = lazy(() => import('./pages/AiOpsPage'));
const RequirementsPage = lazy(() => import('./pages/RequirementsPage'));
const KnowledgeBasesPage = lazy(() => import('./pages/KnowledgeBasesPage'));
const AiCaseGenerationPage = lazy(() => import('./pages/AiCaseGenerationPage'));
const FunctionalTestCasesPage = lazy(
  () => import('./pages/FunctionalTestCasesPage')
);
const QualityGatesPage = lazy(() => import('./pages/QualityGatesPage'));
const DefectsPage = lazy(() => import('./pages/DefectsPage'));
const FormatCompareToolsPage = lazy(() => import('./pages/tools/FormatCompareToolsPage'));
const TextConvertToolsPage = lazy(() => import('./pages/tools/TextConvertToolsPage'));
const DataLogToolsPage = lazy(() => import('./pages/tools/DataLogToolsPage'));
const ServerConsolePage = lazy(() => import('./pages/tools/ServerConsolePage'));

/**
 * 路由表单独导出，供 <Routes> 与标签页保活容器共用：
 * 保活容器需要用 matchRoutes 找到当前页面元素并缓存起来。
 */
export const routeObjects: RouteObject[] = [
  { path: '/login', element: <LoginPage /> },
  {
    element: <AppLayout />,
    children: [
      { path: '/dashboard', element: <DashboardPage /> },
      { path: '/jobs', element: <JobsPage /> },
      { path: '/quick-test', element: <QuickTestPage /> },
      { path: '/tools', element: <Navigate to="/tools/format-compare" replace /> },
      { path: '/tools/format-compare', element: <FormatCompareToolsPage /> },
      { path: '/tools/text-convert', element: <TextConvertToolsPage /> },
      { path: '/tools/data-log', element: <DataLogToolsPage /> },
      { path: '/tools/server-console', element: <ServerConsolePage /> },
      { path: '/tools/json-format', element: <Navigate to="/tools/format-compare?tab=json-format" replace /> },
      { path: '/tools/json-compare', element: <Navigate to="/tools/format-compare?tab=json-compare" replace /> },
      { path: '/tools/sql-format', element: <Navigate to="/tools/format-compare?tab=sql-format" replace /> },
      { path: '/tools/text-compare', element: <Navigate to="/tools/format-compare?tab=text-compare" replace /> },
      { path: '/tools/regex', element: <Navigate to="/tools/text-convert?tab=regex" replace /> },
      { path: '/tools/encoding', element: <Navigate to="/tools/text-convert?tab=encoding" replace /> },
      { path: '/tools/timestamp', element: <Navigate to="/tools/text-convert?tab=timestamp" replace /> },
      { path: '/tools/word-count', element: <Navigate to="/tools/text-convert?tab=word-count" replace /> },
      { path: '/tools/data-generator', element: <Navigate to="/tools/data-log?tab=data-generator" replace /> },
      { path: '/tools/log-analysis', element: <Navigate to="/tools/data-log?tab=log-analysis" replace /> },
      { path: '/json-compare', element: <Navigate to="/tools/format-compare?tab=json-compare" replace /> },
      { path: '/api-list', element: <ApiListPage /> },
      { path: '/api-assets', element: <ApiAssetsPage /> },
      { path: '/api-workbench', element: <ApiWorkbenchPage /> },
      { path: '/projects', element: <ProjectsPage /> },
      { path: '/import', element: <ImportPage /> },
      { path: '/environments', element: <EnvironmentsPage /> },
      { path: '/variables', element: <GlobalVariablesPage /> },
      { path: '/test-cases', element: <TestCasesPage /> },
      { path: '/test-plans', element: <TestPlansPage /> },
      { path: '/reports', element: <ReportsPage /> },
      { path: '/coverage', element: <CoveragePage /> },
      { path: '/api-case-generation', element: <ApiCaseGenerationPage /> },
      { path: '/api-case-management', element: <ApiCaseManagementPage /> },
      { path: '/scheduled-tasks', element: <ScheduledTasksPage /> },
      { path: '/mock-service', element: <MockServicePage /> },
      { path: '/contracts', element: <ContractsPage /> },
      { path: '/workflows', element: <WorkflowsPage /> },
      { path: '/history', element: <HistoryPage /> },
      { path: '/ai', element: <AIPage /> },
      { path: '/requirements', element: <RequirementsPage /> },
      { path: '/knowledge-bases', element: <KnowledgeBasesPage /> },
      { path: '/ai-case-generation', element: <AiCaseGenerationPage /> },
      { path: '/functional-test-cases', element: <FunctionalTestCasesPage /> },
      { path: '/ui-test-cases', element: <UiTestCasesPage /> },
      { path: '/ui-test-suites', element: <UiTestSuitesPage /> },
      { path: '/step-library', element: <StepLibraryPage /> },
      { path: '/ui-elements', element: <UiElementsPage /> },
      { path: '/ui-test-records', element: <UiTestRecordsPage /> },
      { path: '/ui-test-logs', element: <UiTestLogsPage /> },
      { path: '/perf-tests', element: <PerformanceTestPage /> },
      { path: '/perf-reports', element: <PerformanceReportPage /> },
      { path: '/perf-dashboard', element: <PerfDashboardPage /> },
      {
        path: '/users',
        element: (
          <RequireAdminRoute permission="user:manage">
            <UsersPage />
          </RequireAdminRoute>
        ),
      },
      {
        path: '/roles',
        element: (
          <RequireAdminRoute permission="role:manage">
            <RolesPage />
          </RequireAdminRoute>
        ),
      },
      { path: '/api-tokens', element: <ApiTokensPage /> },
      { path: '/ci-cd', element: <CiCdPage /> },
      { path: '/test-data', element: <TestDataPage /> },
      { path: '/auto-test', element: <AutoTestPage /> },
      { path: '/notifications', element: <NotificationsPage /> },
      { path: '/knowledge/defects', element: <DefectPatternsPage /> },
      { path: '/knowledge/rules', element: <BusinessRulesPage /> },
      { path: '/knowledge/interfaces', element: <InterfaceKnowledgePage /> },
      {
        path: '/audit-logs',
        element: (
          <RequireAdminRoute>
            <AuditLogsPage />
          </RequireAdminRoute>
        ),
      },
      { path: '/ai-ops', element: <AiOpsPage /> },
      { path: '/quality-gates', element: <QualityGatesPage /> },
      { path: '/defects', element: <DefectsPage /> },
      { path: '*', element: <Navigate to="/dashboard" replace /> },
    ],
  },
];
