import { appendQueryParams, toCurl } from '../../../utils/tools/curl';

export type CodeSnippetLanguage =
  | 'curl'
  | 'fetch'
  | 'axios'
  | 'python-requests'
  | 'python-httpx';

export const CODE_SNIPPET_OPTIONS: Array<{
  label: string;
  value: CodeSnippetLanguage;
}> = [
  { label: 'cURL', value: 'curl' },
  { label: 'JS Fetch', value: 'fetch' },
  { label: 'JS Axios', value: 'axios' },
  { label: 'Python requests', value: 'python-requests' },
  { label: 'Python httpx', value: 'python-httpx' },
];

export interface CodeSnippetInput {
  method: string;
  url: string;
  headers: Record<string, string>;
  params: Record<string, unknown>;
  body: unknown;
}

function serializeBody(body: unknown): string | null {
  if (body === undefined || body === null || body === '') return null;
  if (typeof body === 'string') return body;
  try {
    return JSON.stringify(body, null, 2);
  } catch {
    return String(body);
  }
}

export function generateCodeSnippet(
  language: CodeSnippetLanguage,
  input: CodeSnippetInput
): string {
  const method = (input.method || 'GET').toUpperCase();
  const fullUrl = appendQueryParams(input.url || '', input.params);
  const headers = input.headers ?? {};
  const hasHeaders = Object.keys(headers).length > 0;
  const serializedBody = serializeBody(input.body);
  const isJsonBody =
    input.body !== null && input.body !== undefined && typeof input.body !== 'string';

  switch (language) {
    case 'curl':
      return toCurl({
        method,
        url: input.url,
        headers,
        params: input.params,
        body: input.body,
      });

    case 'fetch': {
      const opts: string[] = [`  method: ${JSON.stringify(method)}`];
      if (hasHeaders) {
        opts.push(`  headers: ${JSON.stringify(headers, null, 2).replace(/\n/g, '\n  ')}`);
      }
      if (serializedBody !== null && method !== 'GET') {
        opts.push(
          isJsonBody
            ? `  body: JSON.stringify(${serializedBody.replace(/\n/g, '\n  ')})`
            : `  body: ${JSON.stringify(serializedBody)}`
        );
      }
      return `const response = await fetch(${JSON.stringify(fullUrl)}, {\n${opts.join(',\n')}\n});\nconst data = await response.json();\nconsole.log(data);`;
    }

    case 'axios': {
      const cfg: string[] = [
        `  method: ${JSON.stringify(method.toLowerCase())}`,
        `  url: ${JSON.stringify(input.url || '')}`,
      ];
      if (Object.keys(input.params ?? {}).length > 0) {
        cfg.push(
          `  params: ${JSON.stringify(input.params, null, 2).replace(/\n/g, '\n  ')}`
        );
      }
      if (hasHeaders) {
        cfg.push(
          `  headers: ${JSON.stringify(headers, null, 2).replace(/\n/g, '\n  ')}`
        );
      }
      if (serializedBody !== null && method !== 'GET') {
        cfg.push(
          `  data: ${
            isJsonBody
              ? serializedBody.replace(/\n/g, '\n  ')
              : JSON.stringify(serializedBody)
          }`
        );
      }
      return `import axios from 'axios';\n\nconst response = await axios({\n${cfg.join(',\n')}\n});\nconsole.log(response.data);`;
    }

    case 'python-requests': {
      const args: string[] = [JSON.stringify(input.url || '')];
      if (Object.keys(input.params ?? {}).length > 0) {
        args.push(`params=${JSON.stringify(input.params, null, 2)}`);
      }
      if (hasHeaders) {
        args.push(`headers=${JSON.stringify(headers, null, 2)}`);
      }
      if (serializedBody !== null && method !== 'GET') {
        args.push(
          isJsonBody
            ? `json=${serializedBody}`
            : `data=${JSON.stringify(serializedBody)}`
        );
      }
      return `import requests\n\nresponse = requests.${method.toLowerCase()}(\n    ${args.join(',\n    ')}\n)\nprint(response.status_code, response.text)`;
    }

    case 'python-httpx': {
      const args: string[] = [JSON.stringify(method), JSON.stringify(input.url || '')];
      if (Object.keys(input.params ?? {}).length > 0) {
        args.push(`params=${JSON.stringify(input.params, null, 2)}`);
      }
      if (hasHeaders) {
        args.push(`headers=${JSON.stringify(headers, null, 2)}`);
      }
      if (serializedBody !== null && method !== 'GET') {
        args.push(
          isJsonBody
            ? `json=${serializedBody}`
            : `content=${JSON.stringify(serializedBody)}`
        );
      }
      return `import httpx\n\nwith httpx.Client() as client:\n    response = client.request(\n        ${args.join(',\n        ')}\n    )\nprint(response.status_code, response.text)`;
    }
  }
}
