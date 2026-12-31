import { lazy } from 'react';
import {
  DatabaseOutlined,
  DiffOutlined,
  FormatPainterOutlined,
  SwapOutlined,
} from '@ant-design/icons';
import ToolWorkbenchPage from './ToolWorkbenchPage';

const JsonFormatterPage = lazy(() => import('./JsonFormatterPage'));
const JsonComparePage = lazy(() => import('./JsonComparePage'));
const SqlFormatterPage = lazy(() => import('./SqlFormatterPage'));
const TextComparePage = lazy(() => import('./TextComparePage'));

export default function FormatCompareToolsPage() {
  return (
    <ToolWorkbenchPage
      icon={<FormatPainterOutlined />}
      title="格式化与对比"
      description="常用结构化格式化与差异对比工具，切换标签页即可在同一工作台完成处理。"
      defaultTab="json-format"
      tabs={[
        {
          key: 'json-format',
          label: 'JSON 格式化',
          icon: <FormatPainterOutlined />,
          content: <JsonFormatterPage />,
        },
        {
          key: 'json-compare',
          label: 'JSON 对比',
          icon: <DiffOutlined />,
          content: <JsonComparePage />,
        },
        {
          key: 'sql-format',
          label: 'SQL 格式化',
          icon: <DatabaseOutlined />,
          content: <SqlFormatterPage />,
        },
        {
          key: 'text-compare',
          label: '文本对比',
          icon: <SwapOutlined />,
          content: <TextComparePage />,
        },
      ]}
    />
  );
}
