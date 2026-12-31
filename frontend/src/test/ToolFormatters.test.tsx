import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { MemoryRouter, Navigate } from 'react-router-dom';
import JsonFormatterPage from '../pages/tools/JsonFormatterPage';
import SqlFormatterPage from '../pages/tools/SqlFormatterPage';
import FormatCompareToolsPage from '../pages/tools/FormatCompareToolsPage';
import TextConvertToolsPage from '../pages/tools/TextConvertToolsPage';
import DataLogToolsPage from '../pages/tools/DataLogToolsPage';
import { toolDefinitions, toolNavChildren } from '../pages/tools/toolCatalog';
import { routeObjects } from '../routes';

function setTextareaValue(element: HTMLTextAreaElement, value: string) {
  const setter = Object.getOwnPropertyDescriptor(
    HTMLTextAreaElement.prototype,
    'value'
  )?.set;
  setter?.call(element, value);
  element.dispatchEvent(new Event('input', { bubbles: true }));
}

describe('工具集：JSON / SQL 格式化与聚合工作台', () => {
  let container: HTMLDivElement;
  let root: Root;

  beforeEach(() => {
    window.localStorage.clear();
    container = document.createElement('div');
    document.body.appendChild(container);
    root = createRoot(container);
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
    window.localStorage.clear();
  });

  function renderPage(node: React.ReactNode) {
    act(() => {
      root.render(<MemoryRouter initialEntries={['/tools']}>{node}</MemoryRouter>);
    });
  }

  it('工具集目录注册了聚合导航（4项），并保留各工具的规范路径', () => {
    const jsonTool = toolDefinitions.find((tool) => tool.id === 'json-format');
    const sqlTool = toolDefinitions.find((tool) => tool.id === 'sql-format');

    expect(jsonTool?.name).toBe('JSON 格式化');
    expect(jsonTool?.path).toBe('/tools/format-compare?tab=json-format');
    expect(sqlTool?.name).toBe('SQL 格式化');
    expect(sqlTool?.path).toBe('/tools/format-compare?tab=sql-format');
    expect(toolNavChildren.map((item) => item.key)).toEqual([
      '/tools/format-compare',
      '/tools/text-convert',
      '/tools/data-log',
      '/tools/server-console',
    ]);
  });

  it('JSON 格式化：输入后实时美化并显示统计信息', () => {
    renderPage(<JsonFormatterPage />);

    const input = container.querySelector<HTMLTextAreaElement>(
      '[data-testid="json-input"]'
    )!;
    act(() => setTextareaValue(input, '{"b":1,"a":[1,2]}'));

    const output = container.querySelector<HTMLTextAreaElement>(
      '[data-testid="json-output"]'
    )!;
    expect(output.value).toBe(['{', '  "b": 1,', '  "a": [', '    1,', '    2', '  ]', '}'].join('\n'));
    expect(container.querySelector('[data-testid="json-stats-type"]')?.textContent).toContain(
      '对象'
    );
  });

  it('JSON 格式化：非法输入展示错误提示而不是结果', () => {
    renderPage(<JsonFormatterPage />);

    const input = container.querySelector<HTMLTextAreaElement>(
      '[data-testid="json-input"]'
    )!;
    act(() => setTextareaValue(input, '{"a":1,}'));

    expect(container.querySelector('[data-testid="json-error"]')).not.toBeNull();
    expect(
      container.querySelector<HTMLTextAreaElement>('[data-testid="json-output"]')!.value
    ).toBe('');
  });

  it('SQL 格式化：点击格式化后输出美化结果', () => {
    renderPage(<SqlFormatterPage />);

    const input = container.querySelector<HTMLTextAreaElement>(
      '[data-testid="sql-input"]'
    )!;
    act(() => setTextareaValue(input, 'select id,name from users where id=1'));

    const formatButton = container.querySelector<HTMLElement>(
      '[data-testid="sql-format"]'
    )!;
    act(() => {
      formatButton.dispatchEvent(new MouseEvent('click', { bubbles: true }));
    });

    const output = container.querySelector<HTMLTextAreaElement>(
      '[data-testid="sql-output"]'
    )!;
    expect(output.value).toContain('SELECT');
    expect(output.value).toContain('\n  id,');
    expect(output.value).toContain('FROM');
    expect(container.querySelector('[data-testid="sql-error"]')).toBeNull();
  });

  it('SQL 格式化：点击压缩输出单行结果', () => {
    renderPage(<SqlFormatterPage />);

    const input = container.querySelector<HTMLTextAreaElement>(
      '[data-testid="sql-input"]'
    )!;
    act(() => setTextareaValue(input, 'SELECT\n  a ,\n  b\nFROM t'));

    const compactButton = container.querySelector<HTMLElement>(
      '[data-testid="sql-compact"]'
    )!;
    act(() => {
      compactButton.dispatchEvent(new MouseEvent('click', { bubbles: true }));
    });

    expect(
      container.querySelector<HTMLTextAreaElement>('[data-testid="sql-output"]')!.value
    ).toBe('SELECT a, b FROM t');
  });

  it('格式化与对比聚合页：默认展示 JSON 格式化，仅一个 h1，支持 ?tab= 与点击切换', async () => {
    const { container: view } = render(
      <MemoryRouter initialEntries={['/tools/format-compare']}>
        <FormatCompareToolsPage />
      </MemoryRouter>
    );

    expect(await screen.findByTestId('json-input')).toBeInTheDocument();
    expect(view.querySelectorAll('h1')).toHaveLength(1);
    expect(screen.getByRole('heading', { name: '格式化与对比' })).toBeInTheDocument();
    expect(screen.getByTestId('json-sample')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('tab', { name: /SQL 格式化/ }));
    expect(await screen.findByTestId('sql-input')).toBeInTheDocument();
    expect(view.querySelectorAll('h1')).toHaveLength(1);

    fireEvent.click(screen.getByRole('tab', { name: /JSON 对比/ }));
    expect(await screen.findByText(/按路径比较两份 JSON/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('tab', { name: /文本对比/ }));
    expect(await screen.findByText(/逐行比较两段文本/)).toBeInTheDocument();
  });

  it('格式化与对比聚合页：通过 ?tab=sql-format 直达 SQL 格式化', async () => {
    render(
      <MemoryRouter initialEntries={['/tools/format-compare?tab=sql-format']}>
        <FormatCompareToolsPage />
      </MemoryRouter>
    );

    expect(await screen.findByTestId('sql-input')).toBeInTheDocument();
  });

  it('文本与转换 / 造数与日志聚合页：支持 Tab 切换且不重复渲染标题', async () => {
    const textView = render(
      <MemoryRouter initialEntries={['/tools/text-convert']}>
        <TextConvertToolsPage />
      </MemoryRouter>
    );
    expect(await screen.findByRole('heading', { name: '文本与转换' })).toBeInTheDocument();
    expect(textView.container.querySelectorAll('h1')).toHaveLength(1);
    fireEvent.click(screen.getByRole('tab', { name: /编码转换/ }));
    expect(await screen.findByText(/常用编码与转义格式互转/)).toBeInTheDocument();
    textView.unmount();

    const dataView = render(
      <MemoryRouter initialEntries={['/tools/data-log']}>
        <DataLogToolsPage />
      </MemoryRouter>
    );
    expect(await screen.findByRole('heading', { name: '造数与日志' })).toBeInTheDocument();
    expect(dataView.container.querySelectorAll('h1')).toHaveLength(1);
    fireEvent.click(screen.getByRole('tab', { name: /日志分析/ }));
    expect(await screen.findByText(/解析日志级别和时间/)).toBeInTheDocument();
  });

  it('旧版工具路由全部重定向到对应聚合页和 ?tab=', () => {
    const layoutRoute = routeObjects.find((r) => Array.isArray(r.children));
    const children = layoutRoute?.children ?? [];
    const expectedRedirects: Record<string, string> = {
      '/tools': '/tools/format-compare',
      '/tools/json-format': '/tools/format-compare?tab=json-format',
      '/tools/json-compare': '/tools/format-compare?tab=json-compare',
      '/json-compare': '/tools/format-compare?tab=json-compare',
      '/tools/sql-format': '/tools/format-compare?tab=sql-format',
      '/tools/text-compare': '/tools/format-compare?tab=text-compare',
      '/tools/regex': '/tools/text-convert?tab=regex',
      '/tools/encoding': '/tools/text-convert?tab=encoding',
      '/tools/timestamp': '/tools/text-convert?tab=timestamp',
      '/tools/word-count': '/tools/text-convert?tab=word-count',
      '/tools/data-generator': '/tools/data-log?tab=data-generator',
      '/tools/log-analysis': '/tools/data-log?tab=log-analysis',
    };

    for (const [legacyPath, target] of Object.entries(expectedRedirects)) {
      const route = children.find((r) => r.path === legacyPath);
      expect(route, `missing route for ${legacyPath}`).toBeDefined();
      const element = route?.element as React.ReactElement<{ to: string; replace?: boolean }>;
      expect(element.type).toBe(Navigate);
      expect(element.props.to).toBe(target);
      expect(element.props.replace).toBe(true);
    }
  });
});
