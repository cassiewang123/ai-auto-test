import { describe, expect, it } from 'vitest';
import { generateCodeSnippet } from '../utils/codeGenerators';

describe('codeGenerators', () => {
  const input = {
    method: 'POST',
    url: 'https://api.example.com/orders',
    headers: { Authorization: 'Bearer tok', 'Content-Type': 'application/json' },
    params: { dryRun: '1' },
    body: { amount: 100 },
  };

  it('generates curl, fetch, axios, requests, and httpx snippets', () => {
    expect(generateCodeSnippet('curl', input)).toContain('curl -X POST');
    expect(generateCodeSnippet('fetch', input)).toContain('await fetch(');
    expect(generateCodeSnippet('axios', input)).toContain('axios({');
    expect(generateCodeSnippet('python-requests', input)).toContain('requests.post(');
    expect(generateCodeSnippet('python-httpx', input)).toContain('client.request(');
  });

  it('Q-OBS-01: 使用 fullUrl 的代码片段不重复拼接同名 query', () => {
    const dupInput = {
      method: 'GET',
      url: 'http://127.0.0.1:18081/echo-target?current=1&size=10&keep=yes',
      headers: {},
      params: { current: '1', size: ['10', '20'] },
      body: null,
    };

    const expectedUrl =
      'http://127.0.0.1:18081/echo-target?keep=yes&current=1&size=10&size=20';
    expect(generateCodeSnippet('curl', dupInput)).toBe(
      `curl -X GET '${expectedUrl}'`
    );

    for (const lang of ['curl', 'fetch'] as const) {
      const snippet = generateCodeSnippet(lang, dupInput);
      expect(snippet).toContain(expectedUrl);
      expect((snippet.match(/current=/g) ?? []).length).toBe(1);
      expect((snippet.match(/size=/g) ?? []).length).toBe(2);
    }
  });

  it('params 为空时 URL 原样保留', () => {
    const fetchSnippet = generateCodeSnippet('fetch', {
      method: 'GET',
      url: 'https://a.test/x?a=1&b=2',
      headers: {},
      params: {},
      body: null,
    });
    expect(fetchSnippet).toContain('"https://a.test/x?a=1&b=2"');
  });
});
