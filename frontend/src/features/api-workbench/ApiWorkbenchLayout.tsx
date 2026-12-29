import { useMemo } from 'react';
import { Drawer, Grid } from 'antd';
import { Panel, PanelGroup, PanelResizeHandle } from 'react-resizable-panels';
import { useWorkbenchStore } from './store/useWorkbenchStore';
import RequestTabBar from './components/tabs/RequestTabBar';
import SubViewBar from './components/tabs/SubViewBar';
import ApiWorkbenchEmptyState from './components/ApiWorkbenchEmptyState';
import type { CallHistoryRecord } from '../../services/api';
import type { StatusCounts } from './utils/caseStatus';
import type { WorkbenchSubView, WorkbenchTab } from './store/types';
import './styles/api-workbench-v2.css';

export interface ApiWorkbenchLayoutProps {
  caseCount?: number;
  groupCount?: number;
  statusCounts?: StatusCounts;
  recentHistory?: CallHistoryRecord[];
  topBarNode?: React.ReactNode;
  workspaceViewMode?: 'workbench' | 'table' | 'import';
  tableViewNode?: React.ReactNode;
  importViewNode?: React.ReactNode;
  sidebarNode?: React.ReactNode;
  requestNode?: (tab: WorkbenchTab) => React.ReactNode;
  responseNode?: (tab: WorkbenchTab) => React.ReactNode;
  subViewNode?: (tab: WorkbenchTab, view: WorkbenchSubView) => React.ReactNode;
  utilityNode?: React.ReactNode;
  onNewCase?: () => void;
  onImportCurl?: () => void;
  onOpenImport?: () => void;
  onOpenFirstCase?: () => void;
  onReplayHistory?: (record: CallHistoryRecord) => void;
}

export default function ApiWorkbenchLayout({
  caseCount = 0,
  groupCount = 0,
  statusCounts,
  recentHistory,
  topBarNode,
  workspaceViewMode = 'workbench',
  tableViewNode,
  importViewNode,
  sidebarNode,
  requestNode,
  responseNode,
  subViewNode,
  utilityNode,
  onNewCase,
  onImportCurl,
  onOpenImport,
  onOpenFirstCase,
  onReplayHistory,
}: ApiWorkbenchLayoutProps) {
  const screens = Grid.useBreakpoint();
  const isMobile = screens.lg === false;

  const tabs = useWorkbenchStore((s) => s.tabs);
  const activeTabId = useWorkbenchStore((s) => s.activeTabId);
  const splitDirection = useWorkbenchStore((s) => s.splitDirection);
  const sidebarCollapsed = useWorkbenchStore((s) => s.sidebarCollapsed);

  const setActiveTab = useWorkbenchStore((s) => s.setActiveTab);
  const pinTab = useWorkbenchStore((s) => s.pinTab);
  const closeTab = useWorkbenchStore((s) => s.closeTab);
  const closeOtherTabs = useWorkbenchStore((s) => s.closeOtherTabs);
  const closeAllTabs = useWorkbenchStore((s) => s.closeAllTabs);
  const openNewDraftTab = useWorkbenchStore((s) => s.openNewDraftTab);
  const setSubView = useWorkbenchStore((s) => s.setSubView);
  const toggleSplitDirection = useWorkbenchStore((s) => s.toggleSplitDirection);
  const toggleSidebar = useWorkbenchStore((s) => s.toggleSidebar);
  const setSidebarCollapsed = useWorkbenchStore((s) => s.setSidebarCollapsed);

  const activeTab = useMemo(
    () => tabs.find((t) => t.id === activeTabId) ?? null,
    [tabs, activeTabId]
  );

  const renderDebugPlaceholder = (label: string) => (
    <div
      style={{
        height: '100%',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        color: '#94a3b8',
        fontSize: 13,
        padding: 16,
      }}
    >
      {label}
    </div>
  );

  const mainContent = (
    <div className="wb-main" data-testid="wb-main-pane">
      <RequestTabBar
        tabs={tabs}
        activeTabId={activeTabId}
        onSelect={setActiveTab}
        onPin={pinTab}
        onClose={closeTab}
        onCloseOthers={closeOtherTabs}
        onCloseAll={closeAllTabs}
        onNewDraft={() => openNewDraftTab({ title: '临时请求', method: 'GET', url: '' })}
      />

      {!activeTab ? (
        <ApiWorkbenchEmptyState
          caseCount={caseCount}
          groupCount={groupCount}
          statusCounts={statusCounts}
          recentHistory={recentHistory}
          onNewDraft={() => openNewDraftTab({ title: '临时请求', method: 'GET', url: '' })}
          onNewCase={onNewCase}
          onImportCurl={onImportCurl}
          onOpenImport={onOpenImport}
          onOpenFirstCase={onOpenFirstCase}
          onReplayHistory={onReplayHistory}
        />
      ) : (
        <>
          <SubViewBar
            tab={activeTab}
            splitDirection={splitDirection}
            sidebarCollapsed={sidebarCollapsed}
            onSubViewChange={(view) => setSubView(activeTab.id, view)}
            onToggleSplit={toggleSplitDirection}
            onToggleSidebar={toggleSidebar}
          />

          {activeTab.activeSubView === 'debug' ? (
            isMobile ? (
              <div style={{ flex: 1, overflow: 'auto', display: 'flex', flexDirection: 'column' }}>
                <div style={{ minHeight: 340, borderBottom: '1px solid #e5e7eb' }}>
                  {requestNode
                    ? requestNode(activeTab)
                    : renderDebugPlaceholder('请求构建区')}
                </div>
                <div style={{ minHeight: 300 }}>
                  {responseNode
                    ? responseNode(activeTab)
                    : renderDebugPlaceholder('响应与诊断区')}
                </div>
              </div>
            ) : (
              <PanelGroup
                key={splitDirection}
                direction={splitDirection}
                autoSaveId={`wb-split-${splitDirection}`}
                className="wb-panel-group"
              >
                <Panel defaultSize={52} minSize={22}>
                  {requestNode
                    ? requestNode(activeTab)
                    : renderDebugPlaceholder('请求构建区')}
                </Panel>
                <PanelResizeHandle
                  className={
                    splitDirection === 'vertical'
                      ? 'wb-resize-handle-h'
                      : 'wb-resize-handle-v'
                  }
                />
                <Panel defaultSize={48} minSize={18}>
                  {responseNode
                    ? responseNode(activeTab)
                    : renderDebugPlaceholder('响应与诊断区')}
                </Panel>
              </PanelGroup>
            )
          ) : (
            <div className="wb-subview-content">
              {subViewNode
                ? subViewNode(activeTab, activeTab.activeSubView)
                : renderDebugPlaceholder(`视图：${activeTab.activeSubView}`)}
            </div>
          )}
        </>
      )}
    </div>
  );

  const sidebarContent = sidebarNode ?? (
    <div className="wb-sidebar">
      <div className="wb-sidebar-header">
        <span style={{ fontWeight: 600, fontSize: 13 }}>接口目录</span>
      </div>
      {renderDebugPlaceholder('目录树加载中...')}
    </div>
  );

  return (
    <div
      className={`wb-root${isMobile ? ' wb-root--mobile' : ''}`}
      data-testid="api-workbench-v2"
    >
      {topBarNode}
      <div className="wb-body">
        {workspaceViewMode === 'table' ? (
          tableViewNode ?? renderDebugPlaceholder('列表视图')
        ) : workspaceViewMode === 'import' ? (
          importViewNode ?? renderDebugPlaceholder('接口导入')
        ) : (
          <>
            {isMobile ? (
              <>
                <Drawer
                  placement="left"
                  open={!sidebarCollapsed}
                  onClose={() => setSidebarCollapsed(true)}
                  size={300}
                  styles={{ body: { padding: 0 }, header: { display: 'none' } }}
                >
                  {sidebarContent}
                </Drawer>
                {mainContent}
              </>
            ) : (
              <PanelGroup
                direction="horizontal"
                autoSaveId="wb-outer-layout"
                className="wb-panel-group"
              >
                {!sidebarCollapsed && (
                  <>
                    <Panel defaultSize={22} minSize={14} maxSize={42} order={1}>
                      {sidebarContent}
                    </Panel>
                    <PanelResizeHandle className="wb-resize-handle-v" />
                  </>
                )}
                <Panel defaultSize={78} minSize={36} order={2}>
                  {mainContent}
                </Panel>
              </PanelGroup>
            )}

            {!isMobile && utilityNode}
          </>
        )}
      </div>
    </div>
  );
}
