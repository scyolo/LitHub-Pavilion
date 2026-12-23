import { readerError } from './reader-errors.js';

const invalid = () => readerError('紧凑检索索引校验失败，请重新发布快照',503,'INVALID_SNAPSHOT');
export function unpackDescriptor(value) {
  if(Array.isArray(value))return value.map(unpackDescriptor);
  if(!value||typeof value!=='object')return value;
  if(Object.hasOwn(value,'$')) {
    const p=value.$;
    if(!Array.isArray(p)||p.length!==3||typeof p[0]!=='string'||!/^[a-z]+$/.test(p[0])
      ||typeof p[1]!=='string'||!/^[0-9a-f]{64}$/.test(p[1])||!Number.isSafeInteger(p[2])||p[2]<0)throw invalid();
    return {path:`${p[0]}-${p[1]}.json.gz`,sha256:p[1],count:p[2],
      ...Object.fromEntries(Object.entries(value).filter(([key])=>key!=='$').map(([key,item])=>[key,unpackDescriptor(item)]))};
  }
  return Object.fromEntries(Object.entries(value).map(([key,item])=>[key,unpackDescriptor(item)]));
}
export function decodeRankingColumns(columns, expectedCount) {
  if (!Array.isArray(columns) || columns.length!==9 || !columns.every(Array.isArray)) throw invalid();
  const count=columns[0].length;
  if ((expectedCount!==undefined&&count!==expectedCount)||columns.some(values=>values.length!==count)) throw invalid();
  const rows=new Array(count);let id=0;
  for(let index=0;index<count;index++) {
    const row=columns.map(values=>values[index]);
    if(!Number.isSafeInteger(row[0])||row[0]<1)throw invalid();
    id+=row[0];if(!Number.isSafeInteger(id))throw invalid();row[0]=id;rows[index]=row;
  }
  return rows;
}
export function decodePostingGroups(groups, wanted = null) {
  const rows=[];
  for(const group of groups) {
    if(!Array.isArray(group)||group.length!==5||typeof group[0]!=='string'
      ||group.slice(1).some(column=>!Array.isArray(column))||group.slice(2).some(column=>column.length!==group[1].length))throw invalid();
    const keep = !wanted || wanted.has(group[0]);
    let id=0;
    for(let index=0;index<group[1].length;index++) {
      const delta=group[1][index];if(!Number.isSafeInteger(delta)||delta<1)throw invalid();id+=delta;
      if(!Number.isSafeInteger(id))throw invalid();
      if (keep) rows.push([group[0],id,group[2][index],group[3][index],group[4][index]]);
    }
  }
  return rows;
}

export function decodeSparsePostingGroups(groups, wanted = null) {
  const segments = new Map();
  for (const group of groups) {
    if (!Array.isArray(group) || group.length !== 5 || typeof group[0] !== 'string'
      || !Array.isArray(group[1]) || !Array.isArray(group[2])
      || !Array.isArray(group[3]) || !Array.isArray(group[4])
      || group[2].length !== group[1].length || group[4].length !== group[3].length
      || group[3].length > group[1].length) throw invalid();
    const token = group[0], idDeltas = group[1], freqs = group[2], titleIdxDeltas = group[3], titlePos = group[4];
    const n = idDeltas.length, m = titleIdxDeltas.length;
    const keep = !wanted || wanted.has(token);
    let id = 0, maxId = 0;
    const ids = keep ? new Float64Array(n) : null;
    const freqArr = keep ? new Uint32Array(n) : null;
    for (let i = 0; i < n; i++) {
      const delta = idDeltas[i], freq = freqs[i];
      if (!Number.isSafeInteger(delta) || delta < 1 || !Number.isSafeInteger(freq) || freq < 1) throw invalid();
      id += delta;
      if (!Number.isSafeInteger(id)) throw invalid();
      if (keep) { ids[i] = id; freqArr[i] = freq; }
      maxId = id;
    }
    let tIdx = -1;
    const tIds = keep ? (maxId <= 0xffffffff ? new Uint32Array(m) : new Float64Array(m)) : null;
    const tPos = keep ? new Array(m) : null;
    for (let j = 0; j < m; j++) {
      const idxDelta = titleIdxDeltas[j], pos = titlePos[j];
      if (!Number.isSafeInteger(idxDelta) || idxDelta < 1) throw invalid();
      tIdx += idxDelta;
      if (tIdx >= n) throw invalid();
      if (typeof pos === 'number') {
        if (!Number.isSafeInteger(pos) || pos < 0) throw invalid();
      } else if (Array.isArray(pos) && pos.length > 0) {
        for (let k = 0; k < pos.length; k++) {
          if (!Number.isSafeInteger(pos[k]) || pos[k] < 0 || (k && pos[k] <= pos[k - 1])) throw invalid();
        }
      } else throw invalid();
      if (keep) { tIds[j] = ids[tIdx]; tPos[j] = pos; }
    }
    if (!keep) continue;
    const compactIds = maxId <= 0xffffffff ? Uint32Array.from(ids) : ids;
    const list = segments.get(token);
    const seg = { ids: compactIds, freqs: freqArr, titleIds: tIds, titlePos: tPos, firstId: n ? compactIds[0] : 0, maxId };
    if (list) list.push(seg); else segments.set(token, [seg]);
  }
  const result = new Map();
  for (const [token, list] of segments) {
    if (list.length === 1) { result.set(token, list[0]); continue; }
    list.sort((a, b) => a.firstId - b.firstId);
    let total = 0, totalT = 0, maxId = 0;
    for (const seg of list) { total += seg.ids.length; totalT += seg.titleIds.length; if (seg.maxId > maxId) maxId = seg.maxId; }
    const ids = maxId <= 0xffffffff ? new Uint32Array(total) : new Float64Array(total);
    const freqs = new Uint32Array(total);
    const titleIds = maxId <= 0xffffffff ? new Uint32Array(totalT) : new Float64Array(totalT);
    const titlePos = new Array(totalT);
    let off = 0, tOff = 0, prevId = 0;
    for (const seg of list) {
      for (let i = 0; i < seg.ids.length; i++) {
        if (seg.ids[i] <= prevId) throw invalid();
        prevId = seg.ids[i];
        ids[off] = prevId; freqs[off] = seg.freqs[i]; off++;
      }
      for (let j = 0; j < seg.titleIds.length; j++) {
        titleIds[tOff] = seg.titleIds[j]; titlePos[tOff] = seg.titlePos[j]; tOff++;
      }
    }
    result.set(token, { ids, freqs, titleIds, titlePos, firstId: total ? ids[0] : 0, maxId });
  }
  return result;
}

export function decodeRankingV3(columns, expectedCount, { venueCount, directionCount, pdfStatusCount, minId, maxId }) {
  if (!Array.isArray(columns) || columns.length !== 9 || !columns.every(Array.isArray)) throw invalid();
  const count = columns[0].length;
  if ((expectedCount !== undefined && count !== expectedCount) || columns.some(values => values.length !== count)) throw invalid();
  const useBitmask = directionCount <= 30;
  const maxMask = useBitmask ? ((1 << directionCount) - 1) : 0;
  const ids = maxId <= 0xffffffff ? new Uint32Array(count) : new Float64Array(count);
  const venues = new Uint16Array(count);
  const years = new Uint16Array(count);
  const pubs = new Uint32Array(count);
  const created = new Uint32Array(count);
  const citations = new Float64Array(count);
  const dirMask = useBitmask ? new Uint32Array(count) : null;
  const dirLists = useBitmask ? null : new Array(count);
  const flags = new Uint16Array(count);
  const docLen = new Uint32Array(count);
  const c0 = columns[0], c1 = columns[1], c2 = columns[2], c3 = columns[3], c4 = columns[4];
  const c5 = columns[5], c6 = columns[6], c7 = columns[7], c8 = columns[8];
  let id = 0;
  for (let i = 0; i < count; i++) {
    const d0 = c0[i], v = c1[i], y = c2[i], p = c3[i], cr = c4[i], ci = c5[i], fl = c7[i], dl = c8[i];
    if (!Number.isSafeInteger(d0) || d0 < 1 || !Number.isSafeInteger(v) || v < 0 || v >= venueCount
        || !Number.isSafeInteger(y) || y < 1 || y > 9999
        || !Number.isSafeInteger(p) || p < 0 || !Number.isSafeInteger(cr) || cr < 0
        || !Number.isSafeInteger(ci) || ci < 0
        || !Number.isSafeInteger(fl) || fl < 0 || (fl >> 1) >= pdfStatusCount
        || !Number.isSafeInteger(dl) || dl < 0) throw invalid();
    id += d0;
    if (!Number.isSafeInteger(id)) throw invalid();
    if (useBitmask) {
      const mask = c6[i];
      if (!Number.isSafeInteger(mask) || mask < 0 || mask > maxMask) throw invalid();
      dirMask[i] = mask;
    } else {
      const list = c6[i];
      if (!Array.isArray(list) || list.some(d => !Number.isSafeInteger(d) || d < 0 || d >= directionCount)) throw invalid();
      dirLists[i] = list;
    }
    ids[i] = id; venues[i] = v; years[i] = y; pubs[i] = p; created[i] = cr;
    citations[i] = ci; flags[i] = fl; docLen[i] = dl;
  }
  if (count && (ids[0] !== minId || id !== maxId)) throw invalid();
  let idToSlot = null;
  const span = maxId - minId + 1;
  if (count && span > 0 && span <= 2000000 && span <= Math.max(count * 8, 65536)) {
    idToSlot = new Int32Array(span).fill(-1);
    for (let i = 0; i < count; i++) idToSlot[ids[i] - minId] = i;
  }
  return { version: 3, count, minId, maxId, ids, venues, years, pubs, created, citations, dirMask, dirLists, flags, docLen, idToSlot };
}
