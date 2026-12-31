import { Suspense, type ReactNode } from 'react';
import { Tabs } from 'antd';
import { useSearchParams } from 'react-router-dom';
import { ToolEmbedProvider } from '../../components/ToolPage';
import '../../styles/tools-workspace.css';

export interface ToolWorkbenchTab {
  key: string;
  label: string;
  icon?: ReactNode;
  content: ReactNode;
}

export interface ToolWorkbenchPageProps {
  icon: ReactNode;
  title: string;
  description: string;
  defaultTab: string;
  tabs: ToolWorkbenchTab[];
}

export default function ToolWorkbenchPage({
  icon,
  title,
  description,
  defaultTab,
  tabs,
}: ToolWorkbenchPageProps) {
  const [searchParams, setSearchParams] = useSearchParams();
  const requested = searchParams.get('tab');
  const activeKey = tabs.some((item) => item.key === requested)
    ? (requested as string)
    : defaultTab;

  const handleTabChange = (nextKey: string) => {
    const next = new URLSearchParams(searchParams);
    next.set('tab', nextKey);
    setSearchParams(next, { replace: true });
  };

  return (
    <div className="tools-workbench">
      <div className="tools-workbench-header">
        <div className="tools-page-heading">
          <span className="tools-workbench-icon">{icon}</span>
          <div>
            <h1 className="tools-page-title">{title}</h1>
            <div className="tools-page-description">{description}</div>
          </div>
        </div>
        <Tabs
          className="tools-workbench-tabs"
          activeKey={activeKey}
          onChange={handleTabChange}
          destroyOnHidden={false}
          items={tabs.map((tab) => ({
            key: tab.key,
            label: (
              <span className="tools-workbench-tab-label">
                {tab.icon}
                <span>{tab.label}</span>
              </span>
            ),
            children: (
              <ToolEmbedProvider>
                <Suspense
                  fallback={
                    <div className="tools-workbench-loading">加载中...</div>
                  }
                >
                  {tab.content}
                </Suspense>
              </ToolEmbedProvider>
            ),
          }))}
        />
      </div>
    </div>
  );
}
