import { describe, expect, it } from 'vitest';
import {
  applyBodyModeContentType,
  applyCaseAuth,
  buildCaseCurlText,
  buildCaseRequestPayload,
  countJsonObjectEntries,
  emptyAuthState,
  extractUrlParamsObject,
  inferAuthStateFromHeaders,
  inferCaseBodyState,
  mapParsedCurlToCaseForm,
  mergeParamsIntoUrl,
  stripUrlQuery,
  type BuildCasePayloadInput,
} from './caseRequestBody';
import { parseCurl } from './tools/curl';

function makeInput(overrides: Partial<BuildCasePayloadInput> = {}): BuildCasePayloadInput {
  return {
    bodyMode: 'none',
    rawLanguage: 'json',
    body: '',
    formBody: '{}',
    graphqlQuery: '',
    graphqlVariables: '{}',
    ...emptyAuthState(),
    headers: '{}',
    params: '{}',
    files: [],
    ...overrides,
  };
}

describe('applyBodyModeContentType', () => {
  it('sets content-type per mode while keeping custom headers and removing duplicates', () => {
    const headers = JSON.stringify({
      'content-type': 'text/plain',
      'Content-Type': 'application/xml',
      'X-Trace': 'abc',
    });
    expect(JSON.parse(applyBodyModeContentType(headers, 'raw', 'json'))).toEqual({
      'X-Trace': 'abc',
      'Content-Type': 'application/json',
    });
    expect(JSON.parse(applyBodyModeContentType(headers, 'form-data'))['Content-Type']).toBe(
      'multipart/form-data'
    );
    expect(JSON.parse(applyBodyModeContentType(headers, 'x-www-form-urlencoded'))['Content-Type']).toBe(
      'application/x-www-form-urlencoded'
    );
    expect(JSON.parse(applyBodyModeContentType(headers, 'graphql'))['Content-Type']).toBe(
      'application/json'
    );
    expect(JSON.parse(applyBodyModeContentType(headers, 'raw', 'xml'))['Content-Type']).toBe(
      'application/xml'
    );
  });

  it('leaves none mode and invalid json untouched', () => {
    expect(applyBodyModeContentType('{"A":"1"}', 'none')).toBe('{"A":"1"}');
    expect(applyBodyModeContentType('{bad', 'raw', 'json')).toBe('{bad');
  });
});

describe('inferCaseBodyState & inferAuthStateFromHeaders', () => {
  it('infers json raw body, plain text, xml and form bodies', () => {
    const jsonState = inferCaseBodyState({
      body: { page: 1 },
      headers: { 'Content-Type': 'application/json' },
    });
    expect(jsonState.bodyMode).toBe('raw');
    expect(jsonState.rawLanguage).toBe('json');
    expect(JSON.parse(jsonState.body)).toEqual({ page: 1 });

    expect(
      inferCaseBodyState({ body: 'SWGDIMAP_ADMIN', headers: { 'Content-Type': 'text/plain' } })
    ).toMatchObject({ bodyMode: 'raw', rawLanguage: 'text', body: 'SWGDIMAP_ADMIN' });

    expect(
      inferCaseBodyState({ body: '<a>1</a>', headers: { 'Content-Type': 'application/xml' } })
    ).toMatchObject({ bodyMode: 'raw', rawLanguage: 'xml' });

    const formState = inferCaseBodyState({
      body: 'username=alice&age=20',
      headers: { 'Content-Type': 'application/x-www-form-urlencoded; charset=UTF-8' },
    });
    expect(formState.bodyMode).toBe('x-www-form-urlencoded');
    expect(JSON.parse(formState.formBody)).toEqual({ username: 'alice', age: '20' });

    expect(
      inferCaseBodyState({ body: { k: 'v' }, headers: { 'Content-Type': 'multipart/form-data; boundary=x' } }).bodyMode
    ).toBe('form-data');
    expect(inferCaseBodyState({ body: 'text', files: [{ filename: 'a.txt' }] }).bodyMode).toBe(
      'form-data'
    );
  });

  it('infers graphql and empty none body', () => {
    const gql = inferCaseBodyState({
      graphql_query: 'query Q($id: ID!) { user(id: $id) { name } }',
      body: { id: 7 },
    });
    expect(gql.bodyMode).toBe('graphql');
    expect(gql.graphqlQuery).toContain('query Q');
    expect(JSON.parse(gql.graphqlVariables)).toEqual({ id: 7 });
    expect(inferCaseBodyState({ body: null }).bodyMode).toBe('none');
  });

  it('infers bearer and utf-8 basic auth', () => {
    expect(
      inferAuthStateFromHeaders({ authorization: 'Bearer {{epToken}}' })
    ).toMatchObject({ authType: 'bearer', authToken: '{{epToken}}' });
    const basic = inferAuthStateFromHeaders({
      Authorization: `Basic ${btoa('alice:secret')}`,
    });
    expect(basic).toMatchObject({ authType: 'basic', authUsername: 'alice', authPassword: 'secret' });
  });
});

describe('buildCaseRequestPayload', () => {
  it('builds json raw payload and strips content-type mismatch', () => {
    const result = buildCaseRequestPayload(
      makeInput({
        bodyMode: 'raw',
        rawLanguage: 'json',
        body: '{"name": "张三", "age": 18}',
        headers: '{"Content-Type": "text/plain", "X-A": "1"}',
      })
    );
    expect(result.ok).toBe(true);
    if (result.ok) {
      expect(result.value.body).toEqual({ name: '张三', age: 18 });
      expect(result.value.headers).toEqual({ 'X-A': '1', 'Content-Type': 'application/json' });
      expect(result.value.graphql_query).toBeNull();
      expect(result.value.files).toEqual([]);
    }
  });

  it('sends raw text body without json validation and sets text/plain', () => {
    const result = buildCaseRequestPayload(
      makeInput({ bodyMode: 'raw', rawLanguage: 'text', body: 'raw text {not json}' })
    );
    expect(result.ok).toBe(true);
    if (result.ok) {
      expect(result.value.body).toBe('raw text {not json}');
      expect(result.value.headers['Content-Type']).toBe('text/plain');
    }
  });

  it('builds urlencoded form and form-data text fields with files', () => {
    const urlencoded = buildCaseRequestPayload(
      makeInput({
        bodyMode: 'x-www-form-urlencoded',
        formBody: '{"username": "admin", "password": "123"}',
      })
    );
    expect(urlencoded.ok).toBe(true);
    if (urlencoded.ok) {
      expect(urlencoded.value.body).toEqual({ username: 'admin', password: '123' });
      expect(urlencoded.value.headers['Content-Type']).toBe('application/x-www-form-urlencoded');
    }

    const files = [
      { field: 'file', filename: 'a.txt', content_type: 'text/plain', content_base64: 'aGk=' },
    ];
    const formData = buildCaseRequestPayload(
      makeInput({ bodyMode: 'form-data', formBody: '{"biz": "SWGD"}', files })
    );
    expect(formData.ok).toBe(true);
    if (formData.ok) {
      expect(formData.value.body).toEqual({ biz: 'SWGD' });
      expect(formData.value.files).toEqual(files);
    }
  });

  it('builds graphql query + variables and rejects empty query', () => {
    const ok = buildCaseRequestPayload(
      makeInput({
        bodyMode: 'graphql',
        graphqlQuery: 'query { ping }',
        graphqlVariables: '{"a": 1}',
      })
    );
    expect(ok.ok).toBe(true);
    if (ok.ok) {
      expect(ok.value.graphql_query).toBe('query { ping }');
      expect(ok.value.body).toEqual({ a: 1 });
    }
    const bad = buildCaseRequestPayload(makeInput({ bodyMode: 'graphql', graphqlQuery: '  ' }));
    expect(bad.ok).toBe(false);
    if (!bad.ok) expect(bad.tabKey).toBe('body');
  });

  it('merges bearer / api_key / basic auth into headers or params and returns target tab on errors', () => {
    const apiKeyResultPayload = buildCaseRequestPayload(
      makeInput({
        authType: 'api_key',
        authApiKeyName: 'api_key',
        authApiKeyValue: 'k-1',
        authApiKeyIn: 'query',
      })
    );
    expect(apiKeyResultPayload.ok).toBe(true);
    if (apiKeyResultPayload.ok) expect(apiKeyResultPayload.value.params.api_key).toBe('k-1');

    const basic = applyCaseAuth(
      { ...emptyAuthState(), authType: 'basic', authUsername: '张三', authPassword: '密' },
      {},
      {}
    );
    expect(basic.headers.Authorization.startsWith('Basic ')).toBe(true);
    expect(inferAuthStateFromHeaders(basic.headers).authUsername).toBe('张三');

    const badHeaders = buildCaseRequestPayload(makeInput({ headers: '[1,2]' }));
    expect(badHeaders.ok).toBe(false);
    if (!badHeaders.ok) expect(badHeaders.tabKey).toBe('headers');

    const badParams = buildCaseRequestPayload(makeInput({ params: '{x' }));
    expect(badParams.ok).toBe(false);
    if (!badParams.ok) expect(badParams.tabKey).toBe('params');
  });
});

describe('URL <-> Params sync and cURL mapping', () => {
  it('merges params into url preserving templates and hash', () => {
    expect(mergeParamsIntoUrl('{{baseUrl}}/a?page=1#top', '{"page": 2, "q": "{{kw}}"}')).toBe(
      '{{baseUrl}}/a?page=2&q={{kw}}#top'
    );
    expect(mergeParamsIntoUrl('http://x/a?p=1', '{}')).toBe('http://x/a');
  });

  it('extracts url params without breaking template placeholders', () => {
    const url = '{{baseUrl}}/swgd/list?token={{epToken}}&page=1';
    expect(extractUrlParamsObject(url)).toEqual({ token: '{{epToken}}', page: '1' });
    expect(stripUrlQuery(url)).toBe('{{baseUrl}}/swgd/list');
    expect(countJsonObjectEntries('{"a":1,"b":2}')).toBe(2);
    expect(countJsonObjectEntries('bad')).toBe(0);
  });

  it('maps parsed cURL with query, urlencoded data and basic auth into form fields', () => {
    const parsed = parseCurl(
      "curl -u alice:123 'http://192.168.1.1/api/login?redirect=/home' -d 'user=bob&pass=1'"
    );
    const mapped = mapParsedCurlToCaseForm(parsed);
    expect(mapped.method).toBe('POST');
    expect(mapped.url).toBe('http://192.168.1.1/api/login');
    expect(JSON.parse(mapped.params)).toEqual({ redirect: '/home' });
    expect(JSON.parse(mapped.headers)['Content-Type']).toBe('application/x-www-form-urlencoded');
    expect(mapped.bodyState.bodyMode).toBe('x-www-form-urlencoded');
    expect(JSON.parse(mapped.bodyState.formBody)).toEqual({ user: 'bob', pass: '1' });
    expect(mapped.authState).toEqual({
      authType: 'basic',
      authUsername: 'alice',
      authPassword: '123',
    });
  });

  it('exports curl text with headers, params and body', () => {
    const curl = buildCaseCurlText('POST', 'http://x/api', {
      headers: { 'Content-Type': 'application/json' },
      params: { page: 1 },
      body: { a: 1 },
    });
    expect(curl).toContain("curl -X POST 'http://x/api?page=1'");
    expect(curl).toContain('--data-raw \'{"a":1}\'');
  });
});
