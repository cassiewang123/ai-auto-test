import { lazy } from 'react';
import { FileSearchOutlined, FileTextOutlined } from '@ant-design/icons';
import ToolWorkbenchPage from './ToolWorkbenchPage';

const DataGeneratorPage = lazy(() => import('./DataGeneratorPage'));
const LogAnalysisPage = lazy(() => import('./LogAnalysisPage'));

export default function DataLogToolsPage() {
  return (
    <ToolWorkbenchPage
      icon={<FileTextOutlined />}
      title="造数与日志"
      description="快速生成测试数据与解析过滤日志，辅助日常接口与缺陷排查。"
      defaultTab="data-generator"
      tabs={[
        {
          key: 'data-generator',
          label: '测试数据生成',
          icon: <FileTextOutlined />,
          content: <DataGeneratorPage />,
        },
        {
          key: 'log-analysis',
          label: '日志分析',
          icon: <FileSearchOutlined />,
          content: <LogAnalysisPage />,
        },
      ]}
    />
  );
}
