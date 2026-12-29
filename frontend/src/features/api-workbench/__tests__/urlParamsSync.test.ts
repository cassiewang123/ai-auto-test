import { describe, expect, it } from 'vitest';
import {
  extractPathParams,
  syncParamsFromUrl,
  syncUrlFromParams,
} from '../utils/urlParamsSync';
import { createKeyValueDraftRow } from '../utils/draftMapper';

describe('urlParamsSync', () => {
  it('extracts :param and {param} path variables while ignoring {{vars}} and query', () => {
    expect(
      extractPathParams('{{baseUrl}}/users/:userId/orders/{orderId}?filter=:ignore')
    ).toEqual(['userId', 'orderId']);
    expect(extractPathParams('https://example.com/{{version}}/items')).toEqual([]);
  });

  it('syncs query params bidirectionally while keeping disabled rows and {{var}}', () => {
    const existing = [
      createKeyValueDraftRow('page', '1', true),
      createKeyValueDraftRow('debug', 'true', false),
    ];
    const fromUrl = syncParamsFromUrl(
      'https://api.test/orders?page=2&token={{epToken}}',
      existing
    );
    expect(fromUrl.map((r) => [r.key, r.value, r.enabled])).toEqual([
      ['page', '2', true],
      ['debug', 'true', false],
      ['token', '{{epToken}}', true],
    ]);

    const backToUrl = syncUrlFromParams('https://api.test/orders?old=1#top', fromUrl);
    expect(backToUrl).toBe('https://api.test/orders?page=2&token={{epToken}}#top');

    const cleared = syncUrlFromParams('https://api.test/orders?page=2#top', [
      createKeyValueDraftRow('debug', 'true', false),
    ]);
    expect(cleared).toBe('https://api.test/orders#top');
  });
});
