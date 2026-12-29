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
});
