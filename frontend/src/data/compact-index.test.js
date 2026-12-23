import {expect,it} from 'vitest';
import {decodePostingGroups,decodeRankingColumns,decodeRankingV3,decodeSparsePostingGroups,unpackDescriptor} from './compact-index.js';

it('decodes column posting groups including record-boundary splits',()=>{
  expect(decodePostingGroups([['learn',[3,7],[8,1],[11,12],[[0],[]]],['learn',[12],[2],[13],[[2]]]]))
    .toEqual([['learn',3,8,11,[0]],['learn',10,1,12,[]],['learn',12,2,13,[2]]]);
});
it('decodes compact rank columns without modifying verified input',()=>{
  const columns=[[3,7],[0,0],[2025,2024],[2,1],[1,2],[5,0],[[0],[0,1]],[0,0],[1,0]];
  const original=structuredClone(columns);
  expect(decodeRankingColumns(columns,2).map(row=>row[0])).toEqual([3,10]);
  expect(columns).toEqual(original);
});
it.each([[[1],[0]],[[0],[0],[2025],[0],[0],[0],[[]],[0],[1]]])('rejects invalid compact rank dimensions or IDs',columns=>{
  expect(()=>decodeRankingColumns(columns)).toThrow();
});
it('expands path pointers from verified compact descriptor bytes',()=>{
  const sha='a'.repeat(64);
  expect(unpackDescriptor({browse:[{$:['browse',sha,128],min_id:1,max_id:150}]})).toEqual(
    {browse:[{path:`browse-${sha}.json.gz`,sha256:sha,count:128,min_id:1,max_id:150}]});
});
it('decodes sparse posting groups, merges segments, and filters wanted tokens',()=>{
  const decoded=decodeSparsePostingGroups([
    ['learn',[3,7],[8,1],[1],[0]],
    ['other',[5],[2],[],[]],
    ['learn',[12],[2],[1],[[2,5]]],
  ],new Set(['learn']));
  expect([...decoded.keys()]).toEqual(['learn']);
  const entry=decoded.get('learn');
  expect([...entry.ids]).toEqual([3,10,12]);
  expect([...entry.freqs]).toEqual([8,1,2]);
  expect([...entry.titleIds]).toEqual([3,12]);
  expect(entry.titlePos).toEqual([0,[2,5]]);
});
it('decodes ranking v3 bitmask columns into compact typed arrays',()=>{
  const cols=[[11,12],[0,1],[2024,2023],[1,0],[0,0],[7,1],[3,2],[0,3],[4,2]];
  const part=decodeRankingV3(cols,2,{venueCount:2,directionCount:2,pdfStatusCount:2,minId:11,maxId:23});
  expect([...part.ids]).toEqual([11,23]);
  expect([...part.dirMask]).toEqual([3,2]);
  expect([...part.flags]).toEqual([0,3]);
  expect([...part.docLen]).toEqual([4,2]);
  expect(part.idToSlot[0]).toBe(0);
  expect(part.idToSlot[12]).toBe(1);
});
