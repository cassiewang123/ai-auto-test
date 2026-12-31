import { describe, expect, it } from 'vitest';
import testSrc from '../pages/PerformanceTestPage.tsx?raw';
import reportSrc from '../pages/PerformanceReportPage.tsx?raw';

describe('Performance tables horizontal scroll (P2-12)', () => {

  it('PerformanceTestPage configures horizontal scroll and fixed action column', () => {
    expect(testSrc).toMatch(/perf-tests-table[\s\S]{0,200}scroll=\{\{ x: 1100 \}\}/);
    expect(testSrc).toMatch(/title: '操作'[\s\S]{0,120}fixed: 'right'/);
  });

  it('PerformanceReportPage configures horizontal scroll for results, detail, and trend tables', () => {
    expect(reportSrc).toMatch(/perf-reports-table[\s\S]{0,120}scroll=\{\{ x: 1080 \}\}/);
    expect(reportSrc).toContain('scroll={{ x: 920 }}');
    expect(reportSrc).toContain('scroll={{ x: 700 }}');
    expect(reportSrc).toMatch(/title: '操作'[\s\S]{0,120}fixed: 'right'/);
  });
});
