// Files are structured-cloned into the browser database. Scope them to the current upload workspace.
function drafts(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open('chungpamo-workspace-drafts', 1);
    request.onupgradeneeded = () => request.result.createObjectStore('ingestion');
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}

export async function readIngestDraft<T>(workspace: string): Promise<T | undefined> {
  const db = await drafts();
  try {
    return await new Promise((resolve, reject) => {
      const request = db.transaction('ingestion').objectStore('ingestion').get(workspace);
      request.onsuccess = () => resolve(request.result as T | undefined);
      request.onerror = () => reject(request.error);
    });
  } finally { db.close(); }
}

export async function writeIngestDraft<T>(workspace: string, data: T): Promise<void> {
  const db = await drafts();
  try {
    await new Promise<void>((resolve, reject) => {
      const transaction = db.transaction('ingestion', 'readwrite');
      transaction.objectStore('ingestion').put(data, workspace);
      transaction.oncomplete = () => resolve();
      transaction.onabort = () => reject(transaction.error);
    });
  } finally { db.close(); }
}

export function readWorkspaceSession<T>(workspace: string, key: string): T | undefined {
  try { return JSON.parse(sessionStorage.getItem(`chungpamo.${workspace}.${key}`) ?? 'null') ?? undefined; }
  catch { return undefined; }
}

export function writeWorkspaceSession<T>(workspace: string, key: string, data: T) {
  try { sessionStorage.setItem(`chungpamo.${workspace}.${key}`, JSON.stringify(data)); }
  catch { /* Browser storage may be unavailable or full. The current page still works. */ }
}
