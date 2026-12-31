import { lazy } from 'react';
import {
  BgColorsOutlined,
  CodeOutlined,
  FieldTimeOutlined,
  FontSizeOutlined,
} from '@ant-design/icons';
import ToolWorkbenchPage from './ToolWorkbenchPage';

const RegexTesterPage = lazy(() => import('./RegexTesterPage'));
const EncodingPage = lazy(() => import('./EncodingPage'));
const TimestampPage = lazy(() => import('./TimestampPage'));
const WordCountPage = lazy(() => import('./WordCountPage'));

export default function TextConvertToolsPage() {
  return (
    <ToolWorkbenchPage
      icon={<CodeOutlined />}
      title="文本与转换"
      description="正则测试、编码互转、时间戳换算与字数统计等本机轻量文本处理工具。"
      defaultTab="regex"
      tabs={[
        {
          key: 'regex',
          label: '正则测试',
          icon: <CodeOutlined />,
          content: <RegexTesterPage />,
        },
        {
          key: 'encoding',
          label: '编码转换',
          icon: <BgColorsOutlined />,
          content: <EncodingPage />,
        },
        {
          key: 'timestamp',
          label: '时间处理',
          icon: <FieldTimeOutlined />,
          content: <TimestampPage />,
        },
        {
          key: 'word-count',
          label: '字数统计',
          icon: <FontSizeOutlined />,
          content: <WordCountPage />,
        },
      ]}
    />
  );
}
