import { createOverviewCache } from './overview-cache.js';
import { createSnapshotStore } from './snapshot-store.js';
import { createSnapshotDispatcher } from './snapshot-dispatcher.js';

const baseUrl = new URL(`${import.meta.env.BASE_URL}snapshot/`, self.location.origin).href;
// A local volume can replace the manifest before (or without) the bundled
// bootstrap. Static Pages deployments switch the entire bundle together.
const preferBootstrap = import.meta.env.VITE_DATA_MODE === 'snapshot' || (!import.meta.env.VITE_DATA_MODE && import.meta.env.PROD);
const store = createSnapshotStore({ baseUrl, preferBootstrap, overviewCache: createOverviewCache(baseUrl), onState: state => self.postMessage({ type: 'state', state }) });
const dispatch = createSnapshotDispatcher(store, data => self.postMessage(data));
self.addEventListener('message', ({ data }) => dispatch(data));
