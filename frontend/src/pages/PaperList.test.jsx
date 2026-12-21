import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, expect, it, vi } from 'vitest';
import PaperList from './PaperList.jsx';
import { api } from '../api.js';

vi.mock('../api.js', () => ({ api: { isSnapshot: true, dashboard: vi.fn(), papers: vi.fn(), search: vi.fn() } }));
const venues = Array.from({ length: 200 }, (_, i) => ({ abbr: `V${String(i).padStart(3, '0')}`, name: `Venue ${i}`, paper_count: 1 }));
beforeEach(() => {
  vi.clearAllMocks();
  api.dashboard.mockResolvedValue({ directions: [], annual: [], venues, configured_venues: venues.length });
  api.papers.mockResolvedValue({ total: 0, items: [], page: 1, size: 20 });
});
function show(url = '/papers') {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<MemoryRouter initialEntries={[url]}><QueryClientProvider client={client}><PaperList /></QueryClientProvider></MemoryRouter>);
}

it('runs only the submitted search, avoiding partial queries during typing pauses', async () => {
  api.search.mockResolvedValue({total: 0, items: [], page: 1, size: 20});
  show();
  await screen.findByRole('button', {name: /^V000/});
  vi.useFakeTimers();
  try {
    const input = screen.getByRole('searchbox', {name: '搜索论文'});
    fireEvent.change(input, {target: {value: 'speculative'}});
    await act(async () => { vi.advanceTimersByTime(800); });
    expect(api.search).not.toHaveBeenCalled();
    fireEvent.change(input, {target: {value: 'speculative decoding'}});
    fireEvent.click(screen.getByRole('button', {name: '搜索', exact: true}));
    await act(async () => { vi.advanceTimersByTime(800); });
    expect(api.search).toHaveBeenCalledTimes(1);
    expect(api.search.mock.calls[0][0]).toMatchObject({q: 'speculative decoding'});
  } finally { vi.useRealTimers(); }
});

it('submits the selected author mode and keeps author filters in the request', async () => {
  api.search.mockResolvedValue({total: 0, items: [], page: 1, size: 20, match_mode: 'author', effective_sort: 'publication_desc'});
  show('/papers?venue=V199&year=2025');
  await screen.findByRole('button', {name: /^V199/});
  fireEvent.change(screen.getByRole('combobox', {name: '检索方式'}), {target: {value: 'author'}});
  const input = screen.getByRole('searchbox', {name: '搜索论文'});
  expect(input).toHaveAttribute('placeholder', expect.stringContaining('Yoshua Bengio'));
  expect(screen.getByText(/姓名各部分匹配同一位作者/)).toBeInTheDocument();
  fireEvent.change(input, {target: {value: 'Yoshua Bengio'}});
  expect(api.search).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button', {name: '搜索', exact: true}));
  await waitFor(() => expect(api.search).toHaveBeenCalledWith(
    expect.objectContaining({q: 'Yoshua Bengio', match: 'author', sort: 'publication_desc', venue: 'V199', year: '2025'}), expect.anything()));
  expect(screen.getByRole('combobox', {name: '论文排序'})).toHaveValue('publication_desc');
  expect(screen.queryByRole('option', {name: '相关性优先'})).not.toBeInTheDocument();
});

it('restores an author URL and submits by enter without losing the chosen sort', async () => {
  api.search.mockResolvedValue({total: 0, items: [], page: 1, size: 20, match_mode: 'author', effective_sort: 'citation_desc'});
  show('/papers?q=Bengio&match=author&sort=citation_desc');
  await waitFor(() => expect(api.search).toHaveBeenCalledWith(expect.objectContaining({q: 'Bengio', match: 'author', sort: 'citation_desc'}), expect.anything()));
  expect(screen.getByRole('combobox', {name: '检索方式'})).toHaveValue('author');
  fireEvent.change(screen.getByRole('searchbox', {name: '搜索论文'}), {target: {value: 'Bengio Yoshua'}});
  fireEvent.submit(screen.getByRole('search'));
  await waitFor(() => expect(api.search.mock.calls.at(-1)[0]).toMatchObject({q: 'Bengio Yoshua', match: 'author', sort: 'citation_desc'}));
});

it('bounds first-page venue DOM while keeping the complete directory reachable', async () => {
  show();
  await screen.findByRole('button', { name: /^V000/ });
  const list = document.querySelector('.venue-filter-options');
  expect(within(list).getAllByRole('button')).toHaveLength(41);
  while (screen.queryByRole('button', { name: /继续显示来源/ })) fireEvent.click(screen.getByRole('button', { name: /继续显示来源/ }));
  expect(within(list).getAllByRole('button')).toHaveLength(201);
});

it('searches all sources rather than only the displayed preview', async () => {
  show(); await screen.findByRole('button', { name: /^V000/ });
  fireEvent.change(screen.getByRole('textbox', { name: '会议 / 期刊' }), { target: { value: 'V199' } });
  expect(await screen.findByRole('button', { name: /^V199/ })).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: /^V000/ })).not.toBeInTheDocument();
});

it('keeps a selected source visible even when it lies outside the initial preview', async () => {
  show('/papers?venue=V199');
  expect(await screen.findByRole('button', { name: /^V199/ })).toHaveClass('selected');
  await waitFor(() => expect(within(document.querySelector('.venue-filter-options')).getAllByRole('button')).toHaveLength(42));
});

it('includes official affiliations when a linked source is chosen and exposes the scope control', async () => {
  api.dashboard.mockResolvedValue({directions: [], annual: [], configured_venues: 1,
    venues: [{abbr: 'VIS', name: 'Visualization', paper_count: 0, associated_paper_count: 12}]});
  show();
  fireEvent.click(await screen.findByRole('button', {name: /^VIS/}));
  await waitFor(() => expect(api.papers).toHaveBeenCalledWith(expect.objectContaining({venue: 'VIS', include_associated: '1'}), expect.anything()));
  expect(screen.getByRole('checkbox', {name: '包含官方期刊发表关联'})).toBeChecked();
  expect(screen.getByText(/关联论文按期刊发表年份筛选/)).toBeInTheDocument();
  const previousCalls = api.papers.mock.calls.length;
  fireEvent.click(screen.getByRole('button', {name: /^全部来源/}));
  await waitFor(() => expect(api.papers.mock.calls.length).toBeGreaterThan(previousCalls));
  expect(api.papers.mock.calls.at(-1)[0]).not.toHaveProperty('include_associated');
});

it('shows a verified accepted paper without calling it a published result or an empty search', async () => {
  api.search.mockResolvedValue({total: 0, items: [], page: 1, size: 20,
    accepted_items: [{reference_id: 'accepted-example', title: 'Future LLM Serving', venue: 'ATC', year: 2026,
      level: 'A', authors: ['Ada Lee'], official_url: 'https://example.org/accepted', preprint_url: null}]});
  show('/papers?q=Future+LLM+Serving');
  expect(await screen.findByRole('link', {name: 'Future LLM Serving'})).toHaveAttribute('href', 'https://example.org/accepted');
  expect(screen.getByText('官方已录用 · 出版待核验')).toBeInTheDocument();
  expect(screen.getByText(/上方录用记录不计入正式论文总数/)).toBeInTheDocument();
  expect(screen.queryByText('清除所有筛选')).not.toBeInTheDocument();
});

it('renders one research-concept explanation without duplicating the alias rewrite banner', async () => {
  api.search.mockResolvedValue({
    total: 1, items: [], page: 1, size: 20, match_mode: 'research',
    query_concepts: [{ id: 'kv_cache_offload', label: 'KV Cache 卸载' }],
    query_rewrite: '(kv OR key) AND (cache OR caching) AND (offload OR offloading OR swap OR swapping)',
    query_unresolved: [],
  });
  show('/papers?q=KV%E5%8D%B8%E8%BD%BD');
  expect(await screen.findByText(/检索已解析为：KV Cache 卸载/)).toBeInTheDocument();
  expect(screen.queryByText(/按常见写法/)).not.toBeInTheDocument();
});

it('explains unresolved-only Chinese queries clearly without showing an alias rewrite banner', async () => {
  api.search.mockResolvedValue({
    total: 0, items: [], page: 1, size: 20, match_mode: 'research',
    query_concepts: [],
    query_rewrite: '未知研究短语',
    query_unresolved: ['未知研究短语'],
  });
  show('/papers?q=%E6%9C%AA%E7%9F%A5%E7%A0%94%E7%A9%B6%E7%9F%AD%E8%AF%AD');
  expect(await screen.findByText(/未匹配到预置研究概念，当前按中文题名词项检索“未知研究短语”/)).toBeInTheDocument();
  expect(screen.queryByText(/按常见写法/)).not.toBeInTheDocument();
});
